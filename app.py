import os, csv, io, secrets, hashlib, math, re, smtplib, ssl, html, base64, json, hmac, time, ipaddress
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.message import EmailMessage
from email.utils import formataddr
from functools import wraps
from flask import Flask, request, jsonify, send_from_directory, Response, g
from flask.json.provider import DefaultJSONProvider
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import BigInteger, UniqueConstraint
from sqlalchemy.types import TypeDecorator
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash, check_password_hash
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from urllib.parse import urlencode, urlsplit
from urllib.request import Request as URLRequest, urlopen
from urllib.error import HTTPError, URLError

def load_local_env():
    """Load simple KEY=VALUE entries without overriding host-provided env vars."""
    env_file = os.path.join(os.path.dirname(__file__), ".env")
    try:
        with open(env_file, encoding="utf-8-sig") as source:
            for raw in source:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                name, value = name.strip(), value.strip()
                if value[:1] in ("'", '"') and value[-1:] == value[:1]:
                    value = value[1:-1]
                if name:
                    os.environ.setdefault(name, value)
    except FileNotFoundError:
        pass


load_local_env()

APP_TIMEZONE = timezone(timedelta(hours=8), "Asia/Manila")


def app_today():
    return datetime.now(APP_TIMEZONE).date()

LEGACY_INSECURE_SECRET = "local-development-only-change-me"  # rejected; never used as a fallback
ALLOWED_APP_ENVS = ("development", "test", "production")


def origin_host(value):
    try:
        return urlsplit(value if "://" in value else f"//{value}").hostname
    except ValueError:
        return None


def is_private_app_host(value):
    host = (origin_host(value) or "").strip().lower()
    if not host:
        return False
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private or address.is_unspecified


def platform_app_base_url():
    for name in ("RENDER_EXTERNAL_URL", "VERCEL_PROJECT_PRODUCTION_URL", "VERCEL_URL"):
        value = (os.environ.get(name) or "").strip()
        if not value:
            continue
        if not value.startswith(("http://", "https://")):
            value = "https://" + value
        return value
    return ""


def configured_app_base_url():
    explicit = (os.environ.get("APP_BASE_URL") or "").strip()
    platform = platform_app_base_url()
    if explicit and not (platform and is_private_app_host(explicit)):
        return explicit
    return platform or explicit


def runtime_config():
    """Read runtime settings and fail closed when configuration is unsafe."""
    environment = (os.environ.get("APP_ENV") or "").strip().lower()
    if environment not in ALLOWED_APP_ENVS:
        raise RuntimeError("APP_ENV must be explicitly set to development, test, or production")
    secret_key = (os.environ.get("SECRET_KEY") or "").strip()
    generated_secret = False
    if not secret_key:
        if environment == "production":
            raise RuntimeError("SECRET_KEY must be configured in production")
        secret_key = secrets.token_urlsafe(48)
        generated_secret = True
    if secret_key == LEGACY_INSECURE_SECRET:
        raise RuntimeError("SECRET_KEY must not use the old development placeholder")
    if environment == "production" and len(secret_key) < 32:
        raise RuntimeError("SECRET_KEY must be at least 32 characters in production")
    database_url = (os.environ.get("DATABASE_URL") or "").strip()
    if not database_url:
        if environment == "production":
            raise RuntimeError("DATABASE_URL must be configured in production")
        database_url = "sqlite:///gastos.db"
    if database_url.startswith(("postgres://", "postgresql://")):
        # Name the installed driver: SQLAlchemy 2.1 otherwise defaults to psycopg 3, which isn't in requirements.txt.
        database_url = "postgresql+psycopg2://" + database_url.split("://", 1)[1]
    if environment == "production":
        configured_base = configured_app_base_url()
        if not configured_base:
            raise RuntimeError("APP_BASE_URL or the hosting platform's public HTTPS URL must be configured in production")
        public_url = urlsplit(configured_base)
        if public_url.scheme != "https" or not public_url.netloc or public_url.username or public_url.password:
            raise RuntimeError("APP_BASE_URL must be a public HTTPS origin in production")
        if is_private_app_host(configured_base):
            raise RuntimeError("APP_BASE_URL must not point to a loopback or private host")
        if public_url.path not in ("", "/") or public_url.query or public_url.fragment:
            raise RuntimeError("APP_BASE_URL must be an origin without a path, query, or fragment")
        if not database_url.startswith("postgresql"):
            raise RuntimeError("DATABASE_URL must point to persistent PostgreSQL in production")
    return environment, secret_key, database_url, generated_secret


APP_ENV, secret, url, generated_secret = runtime_config()

CENTAVO = Decimal("0.01")
ZERO_MONEY = Decimal("0.00")


class CentavoAmount(TypeDecorator):
    """Store currency as whole centavos and expose exact Decimal peso values."""
    impl = BigInteger
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        try:
            pesos = Decimal(str(value)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("Invalid money amount")
        return int(pesos * 100)

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return (Decimal(str(value)) / 100).quantize(CENTAVO)


class GastosJSONProvider(DefaultJSONProvider):
    @staticmethod
    def default(value):
        if isinstance(value, Decimal):
            return float(value.quantize(CENTAVO, rounding=ROUND_HALF_UP))
        return DefaultJSONProvider.default(value)


app = Flask(__name__, static_folder="public", static_url_path="")
app.json_provider_class = GastosJSONProvider
app.json = GastosJSONProvider(app)
app.config.update(SQLALCHEMY_DATABASE_URI=url,
                  SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True})
if generated_secret:
    app.logger.warning("SECRET_KEY is not set; using an ephemeral %s key. Sessions will reset when the process restarts.", APP_ENV)
db = SQLAlchemy(app)
ser = URLSafeTimedSerializer(secret)
invite_ser = URLSafeTimedSerializer(secret, salt="gastos-invitation-v1")
reset_ser = URLSafeTimedSerializer(secret, salt="gastos-password-reset-v1")
LIMIT = {"free": 4, "premium": 10}
FREE_BUDGETS = 3
MAX_WALLETS = 10  # per account
FAMILY_ROLES = ("Parent", "Member")
ACCOUNT_KINDS = ("Cash", "Bank", "E-wallet", "Credit", "Other")
SIGNIN_IP_LIMIT = (60, 15 * 60)
SIGNIN_EMAIL_LIMIT = (5, 15 * 60)
SIGNUP_IP_LIMIT = (10, 60 * 60)
RESET_IP_LIMIT = (10, 60 * 60)
RESET_EMAIL_LIMIT = (5, 15 * 60)
INVITE_OWNER_LIMIT = (20, 60 * 60)
INVITE_RECIPIENT_LIMIT = (5, 60 * 60)
EMAIL_GLOBAL_LIMIT = (100, 60 * 60)
EMAIL_RECIPIENT_LIMIT = (10, 60 * 60)
PASSWORD_RESET_MESSAGE = "If an account exists for that email and email delivery is available, a password reset link will arrive shortly."


def can_manage_finances(user=None):
    user = user or g.u
    return bool(user.is_owner or user.role == "Parent")


class Family(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    plan = db.Column(db.String(20), default="free")
    paymongo_customer_id = db.Column(db.String(100), unique=True)


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(200), unique=True, nullable=False)
    pw = db.Column(db.String(300), nullable=False)
    role = db.Column(db.String(40), default="Member")
    is_owner = db.Column(db.Boolean, default=False)
    family_id = db.Column(db.Integer, db.ForeignKey("family.id"))
    session_version = db.Column(db.Integer, nullable=False, default=0)
    reset_token_hash = db.Column(db.String(64))
    reset_requested_at = db.Column(db.DateTime)
    avatar_data = db.Column(db.Text)


class Invite(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False)
    email = db.Column(db.String(200), nullable=False)
    token_hash = db.Column(db.String(64), unique=True)
    token_nonce = db.Column(db.String(64))
    role = db.Column(db.String(40), default="Member")
    inviter_id = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime)
    accepted_at = db.Column(db.DateTime)
    revoked_at = db.Column(db.DateTime)
    delivery_status = db.Column(db.String(24), nullable=False, default="manual_share")
    delivery_attempted_at = db.Column(db.DateTime)


class Subscription(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    owner_id = db.Column(db.Integer, index=True)
    plan = db.Column(db.String(20), nullable=False)
    period = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(30), nullable=False, default="pending_payment")
    provider_reference = db.Column(db.String(200), unique=True)
    payment_intent_id = db.Column(db.String(100), unique=True)
    payment_method = db.Column(db.String(24))
    start_date = db.Column(db.Date)
    expires_at = db.Column(db.Date)
    cancelled_at = db.Column(db.DateTime)
    renewal_preference = db.Column(db.Boolean, nullable=False, default=False)
    payment_mode = db.Column(db.String(12), nullable=False, default="live")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SubscriptionPayment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    subscription_id = db.Column(db.Integer, db.ForeignKey("subscription.id"), nullable=False, index=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    amount = db.Column(db.Integer, nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="PHP")
    payment_method = db.Column(db.String(24), nullable=False)
    reference = db.Column(db.String(80), nullable=False, unique=True)
    idempotency_key = db.Column(db.String(100), unique=True)
    status = db.Column(db.String(20), nullable=False, default="pending")
    payment_mode = db.Column(db.String(12), nullable=False)
    paid_at = db.Column(db.DateTime)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class WebhookEvent(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    provider_event_id = db.Column(db.String(120), unique=True, nullable=False)
    received_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class RateLimit(db.Model):
    """Short-lived counters keyed by a hashed scope and value."""
    key = db.Column(db.String(200), primary_key=True)
    count = db.Column(db.Integer, nullable=False, default=0)
    window_started = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)


class Account(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(30), nullable=False, default="Cash")
    opening_balance = db.Column(CentavoAmount(), nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Tx(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True)
    user_id = db.Column(db.Integer)
    account_id = db.Column(db.Integer, db.ForeignKey("account.id"), index=True)
    kind = db.Column(db.String(10))  # income | expense
    amount = db.Column(CentavoAmount())
    category = db.Column(db.String(60))
    note = db.Column(db.String(200), default="")
    date = db.Column(db.Date, default=app_today)
    status = db.Column(db.String(12), nullable=False, default="approved", server_default="approved")  # approved | pending | rejected
    receipt_data = db.Column(db.Text)
    wallet_id = db.Column(db.Integer, index=True)  # optional: which Cash/Card wallet this money moved through
    responsible_id = db.Column(db.Integer, index=True)  # person the expense belongs to; user_id remains recorder


class Wallet(db.Model):
    """A Cash Wallet or Card Wallet that belongs to one user account (private to that account).

    Its balance is opening_balance plus the approved transactions that account linked to it.

    For credit cards opening_balance is stored negative (money owed), so one formula covers every wallet.
    Only the last 4 digits of a card are stored: never the full number, expiry or CVV.
    """
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, index=True, nullable=False)
    kind = db.Column(db.String(20), nullable=False)  # cash | bank | ewallet | legacy card
    name = db.Column(db.String(80), nullable=False)
    bank = db.Column(db.String(80))
    description = db.Column(db.String(200))
    archived = db.Column(db.Boolean, nullable=False, default=False)
    card_type = db.Column(db.String(10))  # debit | credit (cards only)
    last4 = db.Column(db.String(4))
    credit_limit = db.Column(CentavoAmount())
    opening_balance = db.Column(CentavoAmount(), nullable=False, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class WalletTransfer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    from_wallet_id = db.Column(db.Integer, nullable=False, index=True)
    to_wallet_id = db.Column(db.Integer, nullable=False, index=True)
    amount = db.Column(CentavoAmount(), nullable=False)
    fee = db.Column(CentavoAmount(), nullable=False, default=0)
    date = db.Column(db.Date, nullable=False, default=app_today)
    note = db.Column(db.String(200), default="")
    request_key = db.Column(db.String(80), unique=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class WalletAdjustment(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    wallet_id = db.Column(db.Integer, nullable=False, index=True)
    amount = db.Column(CentavoAmount(), nullable=False)  # signed delta, not an income/expense
    reason = db.Column(db.String(200), nullable=False)
    date = db.Column(db.Date, nullable=False, default=app_today)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class WalletReclassification(db.Model):
    """Audit trail for moving an existing wallet opening balance into dated income."""
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    user_id = db.Column(db.Integer, nullable=False, index=True)
    wallet_id = db.Column(db.Integer, nullable=False, index=True)
    transaction_id = db.Column(db.Integer, nullable=False, index=True)
    amount = db.Column(CentavoAmount(), nullable=False)
    original_date = db.Column(db.Date, nullable=False)
    reason = db.Column(db.String(200), nullable=False, default="")
    status = db.Column(db.String(12), nullable=False, default="active")
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Transfer(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True, nullable=False)
    from_account_id = db.Column(db.Integer, nullable=False)
    to_account_id = db.Column(db.Integer, nullable=False)
    amount = db.Column(CentavoAmount(), nullable=False)
    date = db.Column(db.Date, default=app_today, nullable=False)
    note = db.Column(db.String(200), default="")
    created_by = db.Column(db.Integer)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Bill(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True)
    name = db.Column(db.String(120))
    amount = db.Column(CentavoAmount())
    due = db.Column(db.Date)
    paid = db.Column(db.Boolean, default=False)


class Goal(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True)
    name = db.Column(db.String(120))
    target = db.Column(CentavoAmount())
    saved = db.Column(CentavoAmount(), default=0)


class GoalContribution(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True, nullable=False)
    goal_id = db.Column(db.Integer, index=True, nullable=False)
    user_id = db.Column(db.Integer)
    member_name = db.Column(db.String(120))
    amount = db.Column(CentavoAmount(), nullable=False)
    note = db.Column(db.String(200), default="")
    date = db.Column(db.Date, default=app_today, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class Budget(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, index=True, nullable=False)
    category = db.Column(db.String(60), nullable=False)
    monthly_limit = db.Column(CentavoAmount(), nullable=False)


class MemberAllocation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    member_id = db.Column(db.Integer, nullable=False, index=True)
    created_by = db.Column(db.Integer, nullable=False)
    kind = db.Column(db.String(20), nullable=False, default="budget")  # budget | allowance_limit | funded_allowance
    name = db.Column(db.String(100), nullable=False)
    amount = db.Column(CentavoAmount(), nullable=False)
    frequency = db.Column(db.String(16), nullable=False, default="monthly")
    category = db.Column(db.String(60))
    start_date = db.Column(db.Date, nullable=False, default=app_today)
    end_date = db.Column(db.Date)
    source_wallet_id = db.Column(db.Integer)
    target_wallet_id = db.Column(db.Integer)
    source_request_id = db.Column(db.Integer)
    carryover = db.Column(db.Boolean, nullable=False, default=False)
    next_run_date = db.Column(db.Date)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


class AllowanceRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    family_id = db.Column(db.Integer, nullable=False, index=True)
    member_id = db.Column(db.Integer, nullable=False, index=True)
    allocation_id = db.Column(db.Integer, db.ForeignKey("member_allocation.id"))
    target_wallet_id = db.Column(db.Integer)
    request_type = db.Column(db.String(16), nullable=False)  # funded | limit
    amount = db.Column(CentavoAmount(), nullable=False)
    reason = db.Column(db.String(200), nullable=False)
    status = db.Column(db.String(16), nullable=False, default="pending")
    response = db.Column(db.String(200), default="")
    transfer_id = db.Column(db.Integer, db.ForeignKey("wallet_transfer.id"))
    requested_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    resolved_by = db.Column(db.Integer)
    resolved_at = db.Column(db.DateTime)


class AllocationPeriod(db.Model):
    __table_args__ = (UniqueConstraint("allocation_id", "period_start", name="uq_allocation_period_start"),)
    id = db.Column(db.Integer, primary_key=True)
    allocation_id = db.Column(db.Integer, db.ForeignKey("member_allocation.id"), nullable=False, index=True)
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    allocated_amount = db.Column(CentavoAmount(), nullable=False)
    carryover_in = db.Column(CentavoAmount(), nullable=False, default=0)
    status = db.Column(db.String(20), nullable=False, default="active")  # active | paid | insufficient | skipped
    transfer_id = db.Column(db.Integer, db.ForeignKey("wallet_transfer.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)


def invitation_digest(inv):
    return hashlib.sha256(f"{inv.id}:{inv.token_nonce}".encode()).hexdigest()


def add_subscription_period(start, period):
    """Add a calendar month or year while clamping month-end dates safely."""
    if period == "annual":
        year, month = start.year + 1, start.month
    else:
        year, month = start.year + (start.month == 12), start.month % 12 + 1
    day = min(start.day, (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day)
    return date(year, month, day)


def configured_payment_mode():
    configured = (os.environ.get("PAYMENT_MODE") or "").strip().lower()
    # Legacy demo opt-in is deliberately limited to local/test environments.
    # A hosted academic demo must explicitly set PAYMENT_MODE=demo.
    mode = configured or ("demo" if os.environ.get("DEMO_PAYMENTS") == "1" and APP_ENV != "production" else "live")
    if mode not in ("demo", "live"):
        return "invalid"
    return mode


def subscription_entitled(subscription, mode=None, today=None):
    mode = mode or configured_payment_mode()
    today = today or app_today()
    if not subscription or subscription.payment_mode != mode or mode not in ("demo", "live"):
        return False
    if subscription.status not in ("active", "past_due", "cancelled"):
        return False
    return bool(subscription.start_date and subscription.expires_at
                and subscription.start_date <= today < subscription.expires_at)


def sync_family_subscription(family):
    """Keep the family entitlement derived from a paid, in-date subscription."""
    if not family:
        return False
    mode, today = configured_payment_mode(), app_today()
    rows = Subscription.query.filter_by(family_id=family.id).order_by(Subscription.id.desc()).all()
    eligible = next((row for row in rows if subscription_entitled(row, mode, today)), None)
    for row in rows:
        if row.payment_mode == mode and row.status in ("active", "past_due") and row.expires_at and row.expires_at <= today:
            row.status = "expired"
            row.updated_at = datetime.utcnow()
    desired = "premium" if eligible else "free"
    if family.plan != desired:
        family.plan = desired
        db.session.flush()
    return bool(eligible)


with app.app_context():
    db.create_all()
    money_v1 = {
        "account": ("opening_balance",), "tx": ("amount",),
        "wallet": ("credit_limit", "opening_balance"),
        "wallet_transfer": ("amount", "fee"), "wallet_adjustment": ("amount",),
        "transfer": ("amount",), "bill": ("amount",), "goal": ("target", "saved"),
        "goal_contribution": ("amount",), "budget": ("monthly_limit",),
        "member_allocation": ("amount",), "allowance_request": ("amount",),
    }
    with db.engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS gastos_schema_migration (version VARCHAR(80) PRIMARY KEY)")
        applied = conn.exec_driver_sql("SELECT version FROM gastos_schema_migration WHERE version = 'money-centavos-v1'").first()
        if not applied:
            tables = set(db.inspect(db.engine).get_table_names())
            for table, columns in money_v1.items():
                if table not in tables:
                    continue
                existing = {c["name"] for c in db.inspect(db.engine).get_columns(table)}
                for column in columns:
                    if column in existing:
                        quoted = db.engine.dialect.identifier_preparer.quote
                        conn.exec_driver_sql(
                            f"UPDATE {quoted(table)} SET {quoted(column)} = CAST(ROUND({quoted(column)} * 100) AS BIGINT) WHERE {quoted(column)} IS NOT NULL"
                        )
            conn.exec_driver_sql("INSERT INTO gastos_schema_migration(version) VALUES ('money-centavos-v1')")
    family_cols = {c["name"] for c in db.inspect(db.engine).get_columns("family")}
    for name, sql in {"paymongo_customer_id": "VARCHAR(100)"}.items():
        if name not in family_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE family ADD COLUMN {name} {sql}")
    sub_cols = {c["name"] for c in db.inspect(db.engine).get_columns("subscription")}
    for name, sql in {"payment_intent_id": "VARCHAR(100)", "payment_method": "VARCHAR(24)",
                      "owner_id": "INTEGER", "start_date": "DATE", "expires_at": "DATE",
                      "cancelled_at": "TIMESTAMP", "renewal_preference": "BOOLEAN NOT NULL DEFAULT FALSE",
                      "payment_mode": "VARCHAR(12) NOT NULL DEFAULT 'live'", "updated_at": "TIMESTAMP"}.items():
        if name not in sub_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE subscription ADD COLUMN {name} {sql}")
    with db.engine.connect() as conn:
        sub_lifecycle_v1 = conn.exec_driver_sql(
            "SELECT version FROM gastos_schema_migration WHERE version = 'subscription-lifecycle-v1'"
        ).first()
    if not sub_lifecycle_v1:
        for sub in Subscription.query.order_by(Subscription.id).all():
            if sub.payment_method == "demo":
                sub.payment_mode = "demo"
                # The former one-click demo shortcut recorded no payment; it is not proof of a paid term.
                if sub.status == "active":
                    sub.status = "legacy_demo_unverified"
            else:
                sub.payment_mode = "live"
            if not sub.owner_id:
                owner_user = User.query.filter_by(family_id=sub.family_id, is_owner=True).first()
                sub.owner_id = owner_user.id if owner_user else None
            if not sub.start_date and sub.status in ("active", "cancelled", "past_due"):
                sub.start_date = (sub.created_at or datetime.utcnow()).date()
            if sub.start_date and not sub.expires_at:
                sub.expires_at = add_subscription_period(sub.start_date, sub.period)
            if not sub.updated_at:
                sub.updated_at = sub.created_at or datetime.utcnow()
        db.session.commit()
        try:
            with db.engine.begin() as conn:
                conn.exec_driver_sql("INSERT INTO gastos_schema_migration(version) VALUES ('subscription-lifecycle-v1')")
        except IntegrityError:
            db.session.rollback()
    user_cols = {c["name"] for c in db.inspect(db.engine).get_columns("user")}
    user_table = db.engine.dialect.identifier_preparer.quote(User.__tablename__)
    for name, sql in {"session_version": "INTEGER NOT NULL DEFAULT 0",
                      "reset_token_hash": "VARCHAR(64)", "reset_requested_at": "TIMESTAMP",
                      "avatar_data": "TEXT"}.items():
        if name not in user_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE {user_table} ADD COLUMN {name} {sql}")
    tx_cols = {c["name"] for c in db.inspect(db.engine).get_columns("tx")}
    for name, sql in {"status": "VARCHAR(12) NOT NULL DEFAULT 'approved'", "receipt_data": "TEXT",
                      "account_id": "INTEGER", "wallet_id": "INTEGER", "responsible_id": "INTEGER"}.items():
        if name not in tx_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE tx ADD COLUMN {name} {sql}")
    with db.engine.begin() as conn:
        legacy_attribution = conn.exec_driver_sql(
            "SELECT version FROM gastos_schema_migration WHERE version = 'tx-responsible-v1'"
        ).first()
        if not legacy_attribution:
            quote = db.engine.dialect.identifier_preparer.quote
            tx_table, user_table = quote(Tx.__tablename__), quote(User.__tablename__)
            conn.exec_driver_sql(
                f"UPDATE {tx_table} SET responsible_id = user_id "
                f"WHERE responsible_id IS NULL AND user_id IS NOT NULL AND EXISTS ("
                f"SELECT 1 FROM {user_table} AS u WHERE u.id = {tx_table}.user_id "
                f"AND u.family_id = {tx_table}.family_id)"
            )
            conn.exec_driver_sql("INSERT INTO gastos_schema_migration(version) VALUES ('tx-responsible-v1')")
    wallet_cols = {c["name"] for c in db.inspect(db.engine).get_columns("wallet")}
    for name, sql in {"description": "VARCHAR(200)", "archived": "BOOLEAN NOT NULL DEFAULT FALSE"}.items():
        if name not in wallet_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE wallet ADD COLUMN {name} {sql}")
    allocation_cols = {c["name"] for c in db.inspect(db.engine).get_columns("member_allocation")}
    for name, sql in {"source_wallet_id": "INTEGER", "target_wallet_id": "INTEGER", "source_request_id": "INTEGER",
                       "carryover": "BOOLEAN NOT NULL DEFAULT FALSE", "next_run_date": "DATE"}.items():
        if name not in allocation_cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE member_allocation ADD COLUMN {name} {sql}")
    with db.engine.begin() as conn:
        conn.exec_driver_sql("CREATE UNIQUE INDEX IF NOT EXISTS uq_member_allocation_source_request ON member_allocation(source_request_id)")
    # Additive migration for databases created by earlier Gastos versions.
    cols ={c["name"] for c in db.inspect(db.engine).get_columns("invite")}
    for name, sql in {
        "token_hash": "VARCHAR(64)", "token_nonce": "VARCHAR(64)", "role": "VARCHAR(40) DEFAULT 'Member'",
        "inviter_id": "INTEGER", "created_at": "TIMESTAMP", "expires_at": "TIMESTAMP",
        "accepted_at": "TIMESTAMP", "revoked_at": "TIMESTAMP",
        "delivery_status": "VARCHAR(24) DEFAULT 'manual_share'", "delivery_attempted_at": "TIMESTAMP",
    }.items():
        if name not in cols:
            with db.engine.begin() as conn:
                conn.exec_driver_sql(f"ALTER TABLE invite ADD COLUMN {name} {sql}")
    # Upgrade pending invitations from the earlier email-only schema to usable links.
    for inv in Invite.query.filter_by(token_nonce=None, accepted_at=None, revoked_at=None):
        inv.token_nonce = secrets.token_urlsafe(24)
        inv.expires_at = datetime.utcnow() + timedelta(days=7)
        signed = invite_ser.dumps({"id": inv.id, "nonce": inv.token_nonce})
        inv.token_hash = hashlib.sha256(signed.encode()).hexdigest()
    # Preserve savings totals from before contribution history existed.
    for goal in Goal.query.all():
        if (goal.saved or 0) > 0 and not GoalContribution.query.filter_by(goal_id=goal.id).first():
            db.session.add(GoalContribution(family_id=goal.family_id, goal_id=goal.id,
                                            amount=goal.saved, member_name="Opening balance",
                                            note="Imported before contribution history"))
    db.session.commit()


def err(m, c=400):
    return jsonify(error=m), c


@app.errorhandler(404)
@app.errorhandler(405)
def api_not_found(e):
    if request.path.startswith("/api/"):
        return err("This API endpoint does not exist" if e.code == 404 else "This method is not allowed here", e.code)
    return e


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    return response


def rate_limit_key(scope, value):
    return f"{scope}:{hashlib.sha256(str(value).encode()).hexdigest()}"


def client_ip():
    if os.environ.get("TRUST_PROXY_HEADERS") == "1":
        forwarded = request.headers.get("X-Forwarded-For", "")
        if forwarded:
            return forwarded.split(",", 1)[0].strip() or "unknown"
    return request.remote_addr or "unknown"


def consume_rate_limit(scope, value, limit, window_seconds, retry=True):
    """Consume one slot for a hashed rate-limit key; return seconds to wait when blocked."""
    now = datetime.utcnow()
    key = rate_limit_key(scope, value)
    RateLimit.query.filter(RateLimit.expires_at <= now).delete(synchronize_session=False)
    row = RateLimit.query.filter_by(key=key).first()
    if row is None:
        row = RateLimit(key=key, count=1, window_started=now,
                        expires_at=now + timedelta(seconds=window_seconds))
        db.session.add(row)
    elif row.count >= limit:
        retry_after = max(1, math.ceil((row.expires_at - now).total_seconds()))
        db.session.commit()
        return retry_after
    else:
        row.count += 1
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        if not retry:
            return window_seconds
        return consume_rate_limit(scope, value, limit, window_seconds, retry=False)
    return None


def rate_limited(retry_after):
    response = jsonify(error="Too many attempts. Please try again later.")
    response.status_code = 429
    response.headers["Retry-After"] = str(max(1, int(retry_after)))
    return response


def email_quota_available(recipient):
    if consume_rate_limit("email-global", "all", *EMAIL_GLOBAL_LIMIT):
        return False
    if consume_rate_limit("email-recipient", recipient.lower(), *EMAIL_RECIPIENT_LIMIT):
        return False
    return True


def body():
    """The JSON request body, or {} when it is missing or not an object."""
    d = request.get_json(silent=True)
    return d if isinstance(d, dict) else {}


def premium():
    return sync_family_subscription(g.f)


def approved_tx():
    return Tx.query.filter_by(family_id=g.f.id, status="approved")


def image_data_url(value):
    """Validate a base64 image data URL; returns an error message or None."""
    match = re.fullmatch(r"data:(image/(?:jpeg|png|webp));base64,([A-Za-z0-9+/]*={0,2})", value)
    if not match or len(value) > 1_400_000:
        return "Choose a JPEG, PNG, or WebP photo smaller than 1 MB"
    try:
        image_bytes = base64.b64decode(match.group(2), validate=True)
    except (ValueError, base64.binascii.Error):
        return "The photo could not be read"
    mime = match.group(1)
    if not ((mime == "image/jpeg" and image_bytes.startswith(b"\xff\xd8\xff")) or
            (mime == "image/png" and image_bytes.startswith(b"\x89PNG\r\n\x1a\n")) or
            (mime == "image/webp" and image_bytes.startswith(b"RIFF") and image_bytes[8:12] == b"WEBP")):
        return "The photo format is invalid"
    return None


@app.get("/health")
def health():
    """Lightweight readiness probe for production hosting platforms."""
    try:
        db.session.execute(db.text("SELECT 1"))
    except Exception:
        db.session.rollback()
        app.logger.exception("Health check database probe failed")
        return jsonify(status="unavailable"), 503
    return jsonify(status="ok"), 200


def auth(f):
    @wraps(f)
    def w(*a, **k):
        try:
            header = request.headers.get("Authorization", "")
            if not header.startswith("Bearer "):
                raise BadSignature("missing bearer token")
            payload = ser.loads(header[7:], max_age=2592000)
        except (BadSignature, SignatureExpired):
            return err("Please sign in", 401)
        if isinstance(payload, dict) and type(payload.get("id")) is int:
            uid, version = payload["id"], payload.get("version")
        elif type(payload) is int:
            uid, version = payload, None  # legacy sessions remain valid until a password reset
        else:
            return err("Please sign in", 401)
        g.u = db.session.get(User, uid)
        if (not g.u or (version is None and g.u.session_version) or
                (version is not None and version != g.u.session_version)):
            return err("Please sign in", 401)
        return f(*a, **k)
    return w


def fam(f):
    @wraps(f)
    @auth
    def w(*a, **k):
        if not g.u.family_id:
            return err("Create a family first")
        g.f = db.session.get(Family, g.u.family_id)
        if not g.f:
            return err("Family not found", 404)
        sync_family_subscription(g.f)
        db.session.commit()
        return f(*a, **k)
    return w


def token(u):
    return ser.dumps({"id": u.id, "version": u.session_version or 0})


def public_app_link(params):
    base = configured_app_base_url()
    if not base:
        raise RuntimeError("APP_BASE_URL must be configured before sending invitations")
    parts = urlsplit(base)
    if (parts.scheme not in ("http", "https") or not parts.netloc or parts.username or parts.password
            or parts.query or parts.fragment):
        raise RuntimeError("APP_BASE_URL must be a valid public app origin without credentials, query, or fragment")
    if APP_ENV == "production" and parts.scheme != "https":
        raise RuntimeError("APP_BASE_URL must use HTTPS in production")
    if APP_ENV == "production" and is_private_app_host(base):
        raise RuntimeError("APP_BASE_URL must not point to a loopback or private host")
    return f"{base.rstrip('/')}/?{urlencode(params)}"


def invitation_link(inv):
    signed = invite_ser.dumps({"id": inv.id, "nonce": inv.token_nonce})
    return public_app_link({"invite": signed})


def invitation_from_token(value):
    try:
        data = invite_ser.loads(value)
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("id"), int):
        return None
    inv = db.session.get(Invite, data.get("id"))
    digest = hashlib.sha256(value.encode()).hexdigest()
    return inv if inv and inv.token_hash and inv.token_nonce == data.get("nonce") and secrets.compare_digest(inv.token_hash, digest) else None


def send_invitation_email(inv, link):
    settings = (os.environ.get("SMTP_HOST"), os.environ.get("SMTP_USERNAME"),
                os.environ.get("SMTP_PASSWORD"), os.environ.get("SMTP_FROM"))
    if not all(settings):
        return "manual_share"
    if not email_quota_available(inv.email):
        app.logger.warning("Invitation email throttled by rate limit")
        return "failed"
    family = db.session.get(Family, inv.family_id)
    inviter = db.session.get(User, inv.inviter_id) if inv.inviter_id else None
    expires = inv.expires_at.strftime("%B %d, %Y %H:%M UTC") if inv.expires_at else "in 7 days"
    inviter_name = " ".join((inviter.name if inviter else "A Gastos family owner").split())[:120]
    family_name = " ".join((family.name if family else "your family").split())[:120]
    message = EmailMessage()
    message["Subject"] = f"You're invited to join {family_name} on Gastos"
    sender = os.environ["SMTP_FROM"]
    if "<" not in sender and "@" in sender:
        sender = formataddr((os.environ.get("SMTP_FROM_NAME", "Gastos"), sender))
    message["From"], message["To"] = sender, inv.email
    message.set_content(
        f"{inviter_name} invited you to join {family_name} on Gastos.\n\n"
        f"ACCEPT YOUR FAMILY INVITATION\n{link}\n\n"
        f"Gastos helps families manage household finances together. This invitation expires {expires}. "
        f"Sign in or create a Gastos account using {inv.email} to accept."
    )
    safe_name, safe_family = html.escape(inviter_name), html.escape(family_name)
    safe_email, safe_link, safe_expires = html.escape(inv.email), html.escape(link, quote=True), html.escape(expires)
    message.add_alternative(f"""<!doctype html>
<html lang="en"><body style="margin:0;background:#f4f7f5;font-family:Arial,sans-serif;color:#1b2430">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px;background:#f4f7f5"><tr><td align="center">
<table role="presentation" width="560" cellspacing="0" cellpadding="0" style="max-width:560px;width:100%;background:#fff;border:1px solid #e1e8e4;border-radius:16px">
<tr><td style="padding:28px 28px 8px;color:#167a55;font-size:24px;font-weight:bold">GASTOS</td></tr>
<tr><td style="padding:16px 28px 8px;font-size:22px;font-weight:bold">You’re invited to join {safe_family}</td></tr>
<tr><td style="padding:0 28px 22px;font-size:15px;line-height:1.6">{safe_name} invited you to manage household finances together on Gastos.</td></tr>
<tr><td align="center" style="padding:0 28px 12px"><a href="{safe_link}" style="display:inline-block;background:#167a55;color:#fff;text-decoration:none;padding:14px 22px;border-radius:8px;font-weight:bold">Accept Family Invitation</a></td></tr>
<tr><td style="padding:0 28px 20px;font-size:13px;line-height:1.6;color:#344054">Invitation link: <a href="{safe_link}" style="color:#167a55;overflow-wrap:anywhere">{safe_link}</a></td></tr>
<tr><td style="padding:0 28px 8px;font-size:13px;line-height:1.6;color:#667085">This invitation is for {safe_email} and expires {safe_expires}. Sign in or create an account with that email address to join.</td></tr>
<tr><td style="padding:0 28px 28px;font-size:12px;line-height:1.6;color:#667085">If the button doesn’t work, copy this link into your browser:<br><a href="{safe_link}" style="color:#167a55;overflow-wrap:anywhere">{safe_link}</a></td></tr>
</table></td></tr></table></body></html>""", subtype="html")
    try:
        host = os.environ["SMTP_HOST"]
        port = int(os.environ.get("SMTP_PORT", "587"))
        with smtplib.SMTP(host, port, timeout=10) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            server.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            server.send_message(message)
        return "sent"
    except (OSError, ValueError, smtplib.SMTPException) as exc:
        code = getattr(exc, "smtp_code", None) or getattr(exc, "errno", None)
        app.logger.error("Invitation email delivery failed (type=%s code=%s)", type(exc).__name__, code)
        return "failed"


def send_and_record_invitation(inv, link):
    status = send_invitation_email(inv, link)
    inv.delivery_status = status
    inv.delivery_attempted_at = datetime.utcnow() if status != "manual_share" else None
    db.session.commit()
    return status


def send_password_reset_email(user, link):
    settings = (os.environ.get("SMTP_HOST"), os.environ.get("SMTP_USERNAME"),
                os.environ.get("SMTP_PASSWORD"), os.environ.get("SMTP_FROM"))
    if not all(settings):
        return "manual_share"
    if not email_quota_available(user.email):
        app.logger.warning("Password reset email throttled by rate limit")
        return "failed"
    message = EmailMessage()
    message["Subject"] = "Reset your Gastos password"
    sender = os.environ["SMTP_FROM"]
    if "<" not in sender and "@" in sender:
        sender = formataddr((os.environ.get("SMTP_FROM_NAME", "Gastos"), sender))
    message["From"], message["To"] = sender, user.email
    message.set_content(f"Use this link to reset your Gastos password. The link expires in 15 minutes.\n\n{link}\n\nIf you did not request a reset, you can ignore this email.")
    safe_link = html.escape(link, quote=True)
    message.add_alternative(f"""<!doctype html><html lang="en"><body style="margin:0;background:#f4f7f5;font-family:Arial,sans-serif;color:#1b2430"><table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="padding:32px 12px;background:#f4f7f5"><tr><td align="center"><table role="presentation" width="560" cellspacing="0" cellpadding="0" style="max-width:560px;width:100%;background:#fff;border:1px solid #e1e8e4;border-radius:16px"><tr><td style="padding:28px;color:#167a55;font-size:24px;font-weight:bold">GASTOS</td></tr><tr><td style="padding:0 28px 12px;font-size:22px;font-weight:bold">Reset your password</td></tr><tr><td style="padding:0 28px 22px;font-size:15px;line-height:1.6">Use the secure button below to choose a new password. This link expires in 15 minutes.</td></tr><tr><td align="center" style="padding:0 28px 24px"><a href="{safe_link}" style="display:inline-block;background:#167a55;color:#fff;text-decoration:none;padding:14px 22px;border-radius:8px;font-weight:bold">Reset Password</a></td></tr><tr><td style="padding:0 28px 28px;font-size:12px;line-height:1.6;color:#667085">If you did not request this change, you can ignore this email.</td></tr></table></td></tr></table></body></html>""", subtype="html")
    try:
        with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=10) as server:
            server.ehlo()
            server.starttls(context=ssl.create_default_context())
            server.ehlo()
            server.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            server.send_message(message)
        return "sent"
    except (OSError, ValueError, smtplib.SMTPException) as exc:
        code = getattr(exc, "smtp_code", None) or getattr(exc, "errno", None)
        app.logger.error("Password reset email failed (type=%s code=%s)", type(exc).__name__, code)
        return "failed"


class PayMongoError(Exception):
    def __init__(self, status=0):
        self.status = status


def paymongo_request(method, path, payload=None, idempotency_key=None):
    key = os.environ.get("PAYMENT_PROVIDER_SECRET", "")
    if not key or os.environ.get("PAYMENT_PROVIDER", "").lower() != "paymongo":
        raise PayMongoError()
    headers = {"Authorization": "Basic " + base64.b64encode((key + ":").encode()).decode(),
               "Accept": "application/json", "Content-Type": "application/json"}
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    body = json.dumps(payload).encode() if payload is not None else None
    req = URLRequest("https://api.paymongo.com/v1" + path, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15) as response:
            content = response.read()
            return json.loads(content) if content else {}
    except HTTPError as exc:
        raise PayMongoError(exc.code) from None
    except (URLError, TimeoutError, OSError, ValueError):
        raise PayMongoError() from None


def apply_subscription_status(subscription, provider_status):
    allowed = {"incomplete", "incomplete_cancelled", "active", "past_due", "unpaid", "cancelled"}
    if provider_status not in allowed:
        return False
    subscription.status = provider_status
    subscription.payment_mode = "live"
    subscription.updated_at = datetime.utcnow()
    if provider_status == "active":
        today = app_today()
        if not subscription.start_date:
            subscription.start_date = today
        if not subscription.expires_at:
            subscription.expires_at = add_subscription_period(subscription.start_date, subscription.period)
    if provider_status == "cancelled":
        subscription.cancelled_at = subscription.cancelled_at or datetime.utcnow()
    family = db.session.get(Family, subscription.family_id)
    if not family:
        return False
    sync_family_subscription(family)
    return True


@app.get("/")
def home():
    return send_from_directory("public", "index.html")


@app.post("/api/password-reset/request")
def password_reset_request():
    d = body()
    email = d.get("email") if isinstance(d.get("email"), str) else ""
    email = email.strip().lower()
    reset_block = consume_rate_limit("reset-ip", client_ip(), *RESET_IP_LIMIT)
    if not reset_block:
        reset_block = consume_rate_limit("reset-email", email or "missing", *RESET_EMAIL_LIMIT)
    if reset_block:
        return jsonify(message=PASSWORD_RESET_MESSAGE)
    user = User.query.filter_by(email=email).first() if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) else None
    now = datetime.utcnow()
    if user and (not user.reset_requested_at or user.reset_requested_at < now - timedelta(minutes=1)):
        try:
            reset_token = reset_ser.dumps({"id": user.id, "nonce": secrets.token_urlsafe(24)})
            user.reset_token_hash = hashlib.sha256(reset_token.encode()).hexdigest()
            user.reset_requested_at = now
            db.session.commit()
            link = public_app_link({"reset": reset_token})
            send_password_reset_email(user, link)
        except (RuntimeError, ValueError):
            db.session.rollback()
            app.logger.error("Password reset link could not be generated; check APP_BASE_URL")
        except Exception:
            db.session.rollback()
            app.logger.exception("Password reset request could not be completed")
    return jsonify(message=PASSWORD_RESET_MESSAGE)


@app.post("/api/password-reset/complete")
def password_reset_complete():
    d = body()
    value = d.get("token") if isinstance(d.get("token"), str) else ""
    password = d.get("password") if isinstance(d.get("password"), str) else ""
    if len(password) < 8:
        return err("Choose a password with at least 8 characters")
    try:
        payload = reset_ser.loads(value, max_age=900)
    except (BadSignature, SignatureExpired, TypeError, ValueError):
        return err("This password reset link is invalid or expired", 400)
    if not isinstance(payload, dict) or not isinstance(payload.get("id"), int):
        return err("This password reset link is invalid or expired", 400)
    user = db.session.get(User, payload["id"])
    digest = hashlib.sha256(value.encode()).hexdigest()
    if (not user or not user.reset_token_hash or
            not secrets.compare_digest(user.reset_token_hash, digest) or
            not user.reset_requested_at or user.reset_requested_at < datetime.utcnow() - timedelta(minutes=15)):
        return err("This password reset link is invalid or expired", 400)
    user.pw = generate_password_hash(password)
    user.session_version = (user.session_version or 0) + 1
    user.reset_token_hash = None
    user.reset_requested_at = None
    db.session.commit()
    return jsonify(ok=1)


@app.post("/api/signup")
def signup():
    rate_block = consume_rate_limit("signup-ip", client_ip(), *SIGNUP_IP_LIMIT)
    if rate_block:
        return rate_limited(rate_block)
    d = body()
    name = d.get("name") if isinstance(d.get("name"), str) else ""
    email = d.get("email") if isinstance(d.get("email"), str) else ""
    pw = d.get("password") if isinstance(d.get("password"), str) else ""
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > 120 or len(email) > 200 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email) or len(pw) < 8:
        return err("Enter a name, valid email and a password of 8+ characters")
    if User.query.filter_by(email=email).first():
        return err("Email already registered")
    invite_token = d.get("invite_token") if isinstance(d.get("invite_token"), str) else ""
    invited = None
    family = None
    if invite_token:
        invited = invitation_from_token(invite_token)
        if (not invited or invited.revoked_at or invited.accepted_at
                or (invited.expires_at and invited.expires_at <= datetime.utcnow())):
            return err("This invitation is invalid, expired, or no longer available", 404)
        if email != invited.email.lower():
            return err("Create the account using the email address this invitation was sent to", 403)
        family = db.session.get(Family, invited.family_id)
        sync_family_subscription(family)
        used = User.query.filter_by(family_id=invited.family_id).count()
        if not family or used >= LIMIT.get(family.plan, LIMIT["free"]):
            return err("This family has reached its member limit", 409)
    u = User(name=name, email=email, pw=generate_password_hash(pw))
    if invited:
        u.family_id, u.role = invited.family_id, invited.role or "Member"
        invited.accepted_at = datetime.utcnow()
    db.session.add(u)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Account registration failed")
        return err("Could not complete registration. Please try again.", 500)
    return jsonify(token=token(u))


@app.post("/api/signin")
def signin():
    d = body()
    email = d.get("email") if isinstance(d.get("email"), str) else ""
    password = d.get("password") if isinstance(d.get("password"), str) else ""
    rate_block = consume_rate_limit("signin-ip", client_ip(), *SIGNIN_IP_LIMIT)
    if not rate_block:
        rate_block = consume_rate_limit("signin-email", email.strip().lower(), *SIGNIN_EMAIL_LIMIT)
    if rate_block:
        return rate_limited(rate_block)
    u = User.query.filter_by(email=email.strip().lower()).first()
    if not u or not check_password_hash(u.pw, password):
        return err("Wrong email or password", 401)
    return jsonify(token=token(u))


@app.get("/api/me")
@auth
def me():
    u, out = g.u, {"id": g.u.id, "name": g.u.name, "email": g.u.email, "family": None}
    if u.family_id:
        f = db.session.get(Family, u.family_id)
        sync_family_subscription(f)
        invites = []
        if u.is_owner:
            invites = [{"id": i.id, "email": i.email, "role": i.role or "Member",
                        "expires": i.expires_at.isoformat() if i.expires_at else None,
                        "status": ("accepted" if i.accepted_at else "revoked" if i.revoked_at else
                                   "expired" if i.expires_at and i.expires_at <= datetime.utcnow() else "pending"),
                        "delivery": i.delivery_status or "manual_share",
                        "link": invitation_link(i) if not i.accepted_at and not i.revoked_at and
                                (not i.expires_at or i.expires_at > datetime.utcnow()) else None}
                       for i in Invite.query.filter_by(family_id=f.id).order_by(Invite.id.desc()).limit(50)]
        out["family"] = {"name": f.name, "plan": f.plan, "limit": LIMIT[f.plan], "owner": u.is_owner,
                         "role": "Owner" if u.is_owner else (u.role or "Member"),
                         "permissions": {"manage_members": bool(u.is_owner),
                                         "manage_finances": can_manage_finances(u),
                                         "manage_billing": bool(u.is_owner)},
                         "members": [{"id": m.id, "name": m.name, "role": m.role, "owner": m.is_owner}
                                     for m in User.query.filter_by(family_id=f.id)],
                         "invites": invites}
    return jsonify(out)


@app.route("/api/profile", methods=["GET", "PUT"])
@auth
def profile():
    if request.method == "GET":
        return jsonify(name=g.u.name, email=g.u.email, avatar_data=g.u.avatar_data)

    data = body()
    name = data.get("name") if isinstance(data.get("name"), str) else g.u.name
    email = data.get("email") if isinstance(data.get("email"), str) else g.u.email
    name, email = name.strip(), email.strip().lower()
    if not name or len(name) > 120:
        return err("Enter a name with no more than 120 characters")
    if len(email) > 200 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        return err("Enter a valid email address")
    if email != g.u.email.lower() and User.query.filter(User.email == email, User.id != g.u.id).first():
        return err("That email address is already registered", 409)

    new_password = data.get("new_password") if isinstance(data.get("new_password"), str) else ""
    current_password = data.get("current_password") if isinstance(data.get("current_password"), str) else ""
    credentials_change = email != g.u.email.lower() or bool(new_password)
    if credentials_change and not check_password_hash(g.u.pw, current_password):
        return err("Enter your current password to change your email or password", 403)
    if new_password and len(new_password) < 8:
        return err("Choose a new password with at least 8 characters")

    if "avatar_data" in data:
        avatar = data.get("avatar_data")
        if avatar == "":
            g.u.avatar_data = None
        elif isinstance(avatar, str):
            problem = image_data_url(avatar)
            if problem:
                return err(problem)
            g.u.avatar_data = avatar
        else:
            return err("The profile photo format is invalid")

    g.u.name, g.u.email = name, email
    password_changed = bool(new_password)
    if password_changed:
        g.u.pw = generate_password_hash(new_password)
        g.u.session_version = (g.u.session_version or 0) + 1
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Profile update failed")
        return err("Could not save profile changes. Please try again.", 500)
    result = {"ok": 1, "name": g.u.name, "email": g.u.email, "avatar_data": g.u.avatar_data}
    if password_changed:
        result["token"] = token(g.u)
    return jsonify(result)


@app.route("/api/family", methods=["GET", "POST"])
@auth
def make_family():
    if request.method == "GET":
        if not g.u.family_id:
            return err("Create or join a family first", 404)
        family = db.session.get(Family, g.u.family_id)
        if not family:
            return err("Family not found", 404)
        sync_family_subscription(family)
        members = User.query.filter_by(family_id=family.id).order_by(User.id).all()
        return jsonify(id=family.id, name=family.name, plan=family.plan,
                       limit=LIMIT.get(family.plan, LIMIT["free"]),
                       role="Owner" if g.u.is_owner else (g.u.role or "Member"),
                       owner=g.u.is_owner,
                       permissions={"manage_members": bool(g.u.is_owner),
                                    "manage_finances": can_manage_finances(g.u),
                                    "manage_billing": bool(g.u.is_owner)},
                       members=[{"id": member.id, "name": member.name,
                                 "role": "Owner" if member.is_owner else (member.role or "Member"),
                                 "owner": bool(member.is_owner)} for member in members])
    d = body()
    if g.u.family_id:
        return err("You already have a family")
    name = d.get("name") if isinstance(d.get("name"), str) else ""
    if not name.strip():
        return err("Family name required")
    role = d.get("role", "Parent")
    if role not in ("Parent", "Member"):
        return err("Choose a supported family role")
    f = Family(name=name.strip()[:120], plan="free")
    db.session.add(f)
    db.session.flush()
    g.u.family_id, g.u.is_owner, g.u.role = f.id, True, role
    db.session.commit()
    return jsonify(ok=1)


@app.delete("/api/family/members/<int:user_id>")
@fam
def remove_family_member(user_id):
    if not g.u.is_owner:
        return err("Only the family owner can remove a member", 403)
    member = User.query.filter_by(id=user_id, family_id=g.f.id).first_or_404()
    if member.id == g.u.id or member.is_owner:
        return err("The family owner cannot be removed", 409)
    # Preserve the account and transaction history; only remove its family access.
    member.family_id = None
    member.role = "Member"
    member.is_owner = False
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Family member removal failed")
        return err("Could not remove this family member. Please try again.", 500)
    return jsonify(ok=1)


@app.put("/api/family/members/<int:user_id>/role")
@fam
def update_family_member_role(user_id):
    if not g.u.is_owner:
        return err("Only the family owner can change member roles", 403)
    member = User.query.filter_by(id=user_id, family_id=g.f.id).first_or_404()
    if member.is_owner:
        return err("The family owner's role cannot be changed", 409)
    role = body().get("role")
    if role not in FAMILY_ROLES:
        return err("Choose Parent or Member")
    member.role = role
    db.session.commit()
    return jsonify(ok=1, member={"id": member.id, "role": member.role})


def next_month_start(day):
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def period_bounds(row, start):
    if row.frequency == "daily":
        end = start
    elif row.frequency == "weekly":
        end = start + timedelta(days=6)
    elif row.frequency == "monthly":
        end = next_month_start(start) - timedelta(days=1)
    elif row.frequency == "custom":
        end = row.end_date or start
    else:
        end = start
    if row.end_date:
        end = min(end, row.end_date)
    return start, end


def period_next_start(row, start):
    if row.frequency == "daily": return start + timedelta(days=1)
    if row.frequency == "weekly": return start + timedelta(days=7)
    if row.frequency == "monthly": return next_month_start(start)
    return None


def allocation_period(row, today=None):
    today = today or app_today()
    if today < row.start_date or (row.end_date and today > row.end_date): return None
    if row.frequency == "daily":
        start = today
    elif row.frequency == "weekly":
        start = row.start_date + timedelta(days=((today-row.start_date).days // 7) * 7)
    elif row.frequency == "monthly":
        start = row.start_date if (row.start_date.year,row.start_date.month)==(today.year,today.month) else today.replace(day=1)
    else:
        start = row.start_date
    return period_bounds(row, start)


def period_spent(row, start, end):
    filters=[Tx.family_id==row.family_id,Tx.kind=="expense",Tx.status=="approved",
             Tx.date>=start,Tx.date<=end,Tx.responsible_id==row.member_id]
    if row.kind == "funded_allowance":
        filters.append(Tx.wallet_id==row.target_wallet_id)
    elif row.category:
        filters.append(Tx.category==row.category)
    return db.session.query(db.func.sum(Tx.amount)).filter(*filters).scalar() or ZERO_MONEY


def ensure_budget_periods(row, today=None):
    """Persist each allowance/budget period once so prior periods remain auditable."""
    if row.kind == "funded_allowance": return
    today=today or app_today()
    start=row.start_date; carry=ZERO_MONEY; count=0
    while start<=today and (not row.end_date or start<=row.end_date) and count<5000:
        first,last=period_bounds(row,start)
        period=AllocationPeriod.query.filter_by(allocation_id=row.id,period_start=first).first()
        if period is None:
            period=AllocationPeriod(allocation_id=row.id,period_start=first,period_end=last,
                                    allocated_amount=row.amount+carry,carryover_in=carry,status="active")
            db.session.add(period);db.session.flush()
        else:
            period.period_end=last;period.carryover_in=carry
            period.allocated_amount=row.amount+carry
        period.status="active" if last>=today else "closed"
        spent=period_spent(row,first,last)
        carry=max(ZERO_MONEY,period.allocated_amount-spent) if row.carryover else ZERO_MONEY
        following=period_next_start(row,start)
        if not following: break
        start=following;count+=1
    if count>=5000:
        raise ValueError("This allocation spans too many periods to build safely")
    db.session.flush()


def process_due_allowances(family_id=None, today=None):
    """Pay due recurring funded allowances once per period, retaining insufficient-funds entries for retry."""
    today=today or app_today(); paid=0
    q=MemberAllocation.query.filter_by(kind="funded_allowance")
    if family_id is not None: q=q.filter_by(family_id=family_id)
    for allocation in q.order_by(MemberAllocation.id):
        next_run=allocation.next_run_date or allocation.start_date
        attempts=0
        while next_run<=today and (not allocation.end_date or next_run<=allocation.end_date) and attempts<5000:
            first,last=period_bounds(allocation,next_run)
            period=AllocationPeriod.query.filter_by(allocation_id=allocation.id,period_start=first).first()
            if period and period.status=="paid":
                next_run=period_next_start(allocation,first)
                if not next_run: break
                allocation.next_run_date=next_run;attempts+=1;continue
            if period is None:
                period=AllocationPeriod(allocation_id=allocation.id,period_start=first,period_end=last,
                                        allocated_amount=allocation.amount,status="active")
                db.session.add(period);db.session.flush()
            source=Wallet.query.filter_by(id=allocation.source_wallet_id,user_id=allocation.created_by,archived=False).first()
            target=Wallet.query.filter_by(id=allocation.target_wallet_id,user_id=allocation.member_id,archived=False).first()
            creator=User.query.filter_by(id=allocation.created_by,family_id=allocation.family_id).first()
            member=User.query.filter_by(id=allocation.member_id,family_id=allocation.family_id).first()
            if not source or not target or not creator or not member:
                period.status="insufficient";db.session.commit();break
            balance=wallet_json(source,wallet_sums(user_id=source.user_id),{})["balance"]
            if balance<allocation.amount:
                period.status="insufficient";db.session.commit();break
            transfer=WalletTransfer(family_id=allocation.family_id,user_id=allocation.created_by,
                from_wallet_id=source.id,to_wallet_id=target.id,amount=allocation.amount,fee=ZERO_MONEY,
                date=first,note=f"Recurring allowance: {allocation.name}",
                request_key=f"allocation-{allocation.id}-{first.isoformat()}")
            db.session.add(transfer);db.session.flush()
            period.transfer_id=transfer.id;period.status="paid"
            next_run=period_next_start(allocation,first)
            allocation.next_run_date=next_run
            db.session.commit();paid+=1;attempts+=1
            if not next_run: break
    return paid


@app.post("/api/cron/allowances")
def allowance_cron():
    configured=(os.environ.get("CRON_SECRET") or "").strip()
    supplied=request.headers.get("Authorization","").removeprefix("Bearer ").strip()
    if not configured:return err("CRON_SECRET is not configured",503)
    if not hmac.compare_digest(configured,supplied):return err("Unauthorized",401)
    try:
        paid=process_due_allowances()
        db.session.commit()
    except Exception:
        db.session.rollback();app.logger.exception("Recurring allowance run failed")
        return err("The recurring allowance run failed and can be retried",500)
    return jsonify(ok=1,paid=paid)


@app.route("/api/family/allocations", methods=["GET", "POST"])
@fam
def family_allocations():
    if request.method == "POST":
        if not can_manage_finances():
            return err("Only a Parent or the family owner can assign a spending limit", 403)
        d=body();kind=d.get("kind","budget")
        try:
            amount=num(d.get("amount"));start=pdate(d.get("start_date"))
            end=date.fromisoformat(d["end_date"]) if d.get("end_date") else None
        except (ValueError,TypeError,KeyError) as e:return err(str(e) or "Enter a valid amount and date")
        name=d.get("name") if isinstance(d.get("name"),str) else ""
        frequency=d.get("frequency","monthly")
        if kind not in ("budget","allowance_limit","funded_allowance"):return err("Choose a spending limit or funded allowance")
        if frequency not in ("daily","weekly","monthly","once","custom"):return err("Choose a valid frequency")
        if kind=="funded_allowance" and frequency not in ("daily","weekly","monthly"):return err("Recurring funded allowances can repeat daily, weekly, or monthly")
        if not name.strip() or len(name)>100:return err("Enter a name up to 100 characters")
        if end and end<start:return err("End date must be on or after the start date")
        member_id=None;source_id=target_id=None
        if kind=="funded_allowance":
            try: request_id=int(d.get("request_id"));source_id=int(d.get("source_wallet_id"))
            except (TypeError,ValueError):return err("Approve a funded allowance request and choose a source wallet")
            approved=AllowanceRequest.query.filter_by(id=request_id,family_id=g.f.id,status="approved",request_type="funded").first()
            if not approved:return err("A funded allowance request must be approved first",409)
            existing=MemberAllocation.query.filter_by(source_request_id=request_id).first()
            if existing:return jsonify(ok=1,id=existing.id,duplicate=1)
            member_id=approved.member_id;target_id=approved.target_wallet_id
            source=Wallet.query.filter_by(id=source_id,user_id=g.u.id,archived=False).first()
            target=Wallet.query.filter_by(id=target_id,user_id=member_id,archived=False).first()
            if not source or not target:return err("Choose your wallet and the member's active allowance wallet")
        else:
            try:member_id=int(d.get("member_id"))
            except (TypeError,ValueError):return err("Choose a family member")
        member=User.query.filter_by(id=member_id,family_id=g.f.id).first()
        if not member:return err("Choose a current family member")
        carryover=kind!="funded_allowance" and d.get("carryover") in (True,"true","1","on")
        row=MemberAllocation(family_id=g.f.id,member_id=member_id,created_by=g.u.id,kind=kind,name=name.strip(),amount=amount,frequency=frequency,category=(d.get("category") or "")[:60] or None,start_date=start,end_date=end,source_wallet_id=source_id,target_wallet_id=target_id,source_request_id=request_id if kind=="funded_allowance" else None,carryover=carryover,next_run_date=start if kind=="funded_allowance" else None)
        try:
            db.session.add(row);db.session.flush()
        except IntegrityError:
            db.session.rollback()
            existing=MemberAllocation.query.filter_by(source_request_id=request_id).first() if kind=="funded_allowance" else None
            if existing:return jsonify(ok=1,id=existing.id,duplicate=1)
            raise
        if kind=="funded_allowance":
            approved_transfer=db.session.get(WalletTransfer,approved.transfer_id) if approved.transfer_id else None
            if approved_transfer and approved_transfer.date>=start:
                first,last=period_bounds(row,start)
                db.session.add(AllocationPeriod(allocation_id=row.id,period_start=first,period_end=last,
                    allocated_amount=approved_transfer.amount,status="paid",transfer_id=approved_transfer.id))
                row.next_run_date=period_next_start(row,start)
        db.session.commit()
        if kind=="funded_allowance": process_due_allowances(g.f.id)
        return jsonify(ok=1,id=row.id)
    member_id=request.args.get("member_id",type=int)
    if member_id is None: member_id=g.u.id
    if member_id!=g.u.id and not can_manage_finances():return err("You can only view your own allocations",403)
    if not User.query.filter_by(id=member_id,family_id=g.f.id).first():return err("Family member not found",404)
    process_due_allowances(g.f.id)
    result=[]
    for row in MemberAllocation.query.filter_by(family_id=g.f.id,member_id=member_id).order_by(MemberAllocation.start_date.desc()):
        period=allocation_period(row)
        allocation_period_row=None;spent=ZERO_MONEY;allocated=row.amount;status="scheduled" if period is None else "active"
        if period:
            a,b=period
            if row.kind!="funded_allowance":ensure_budget_periods(row)
            allocation_period_row=AllocationPeriod.query.filter_by(allocation_id=row.id,period_start=a).first()
            if allocation_period_row:
                allocated=allocation_period_row.allocated_amount;status=allocation_period_row.status
            spent=period_spent(row,a,b)
        result.append({"id":row.id,"member_id":member_id,"kind":row.kind,"name":row.name,"amount":allocated,"base_amount":row.amount,"frequency":row.frequency,"category":row.category,"start_date":row.start_date.isoformat(),"end_date":row.end_date.isoformat() if row.end_date else None,"spent":spent,"remaining":max(ZERO_MONEY,allocated-spent).quantize(CENTAVO),"percent":round(spent*100/allocated) if allocated else 0,"period_start":period[0].isoformat() if period else None,"period_end":period[1].isoformat() if period else None,"next_run_date":row.next_run_date.isoformat() if row.next_run_date else None,"carryover":row.carryover,"status":status})
    db.session.commit()
    return jsonify(result)


@app.get("/api/family/allocations/<int:allocation_id>/history")
@fam
def allocation_history(allocation_id):
    row=MemberAllocation.query.filter_by(id=allocation_id,family_id=g.f.id).first_or_404()
    if row.member_id!=g.u.id and not can_manage_finances():return err("You can only view your own allowance history",403)
    process_due_allowances(g.f.id)
    if row.kind!="funded_allowance":ensure_budget_periods(row)
    history=[]
    for p in AllocationPeriod.query.filter_by(allocation_id=row.id).order_by(AllocationPeriod.period_start.desc()).limit(120):
        spent=period_spent(row,p.period_start,p.period_end)
        history.append({"period_start":p.period_start.isoformat(),"period_end":p.period_end.isoformat(),"allocated":p.allocated_amount,"carryover_in":p.carryover_in,"spent":spent,"remaining":max(ZERO_MONEY,p.allocated_amount-spent).quantize(CENTAVO),"status":p.status,"transfer_id":p.transfer_id})
    db.session.commit()
    return jsonify(history)


def allowance_request_json(row):
    member = User.query.get(row.member_id)
    allocation = MemberAllocation.query.get(row.allocation_id) if row.allocation_id else None
    return {"id": row.id, "member_id": row.member_id, "member": member.name if member else "Former member",
            "allocation_id": row.allocation_id, "allocation": allocation.name if allocation else None,
            "type": row.request_type, "amount": row.amount, "reason": row.reason, "status": row.status,
            "response": row.response, "requested_at": row.requested_at.isoformat(),
            "resolved_at": row.resolved_at.isoformat() if row.resolved_at else None}


@app.route("/api/family/allowance-requests", methods=["GET", "POST"])
@fam
def allowance_requests():
    if request.method == "GET":
        q = AllowanceRequest.query.filter_by(family_id=g.f.id)
        if not can_manage_finances():
            q = q.filter_by(member_id=g.u.id)
        elif request.args.get("member_id", type=int):
            q = q.filter_by(member_id=request.args.get("member_id", type=int))
        status = request.args.get("status")
        if status in ("pending", "approved", "rejected", "canceled"):
            q = q.filter_by(status=status)
        return jsonify([allowance_request_json(x) for x in q.order_by(AllowanceRequest.requested_at.desc()).limit(100)])
    d = body()
    try:
        amount = num(d.get("amount"))
    except ValueError as e:
        return err(str(e))
    request_type = d.get("type", "funded")
    reason = d.get("reason") if isinstance(d.get("reason"), str) else ""
    allocation_id = d.get("allocation_id")
    if not can_manage_finances() and request_type not in ("funded", "limit"):
        return err("Choose a funded allowance or limit increase")
    if request_type not in ("funded", "limit") or not reason.strip() or len(reason) > 200:
        return err("Enter a request type and a reason up to 200 characters")
    allocation = None
    if allocation_id not in (None, ""):
        try:
            allocation_id = int(allocation_id)
        except (TypeError, ValueError):
            return err("Choose a valid allowance")
        allocation = MemberAllocation.query.filter_by(id=allocation_id, family_id=g.f.id, member_id=g.u.id).first()
        if not allocation:
            return err("That allowance is not assigned to you", 403)
    if request_type == "limit" and not allocation:
        return err("Choose the spending limit you want to increase")
    target_wallet_id = None
    if request_type == "funded":
        try: target_wallet_id = int(d.get("target_wallet_id"))
        except (TypeError, ValueError): return err("Choose the wallet where you want to receive the allowance")
        if not Wallet.query.filter_by(id=target_wallet_id, user_id=g.u.id, archived=False).first():
            return err("Choose one of your active wallets", 403)
    row = AllowanceRequest(family_id=g.f.id, member_id=g.u.id, allocation_id=allocation.id if allocation else None,
                          target_wallet_id=target_wallet_id, request_type=request_type, amount=amount, reason=reason.strip())
    db.session.add(row); db.session.commit()
    return jsonify(ok=1, id=row.id, status=row.status)


@app.post("/api/family/allowance-requests/<int:request_id>/decision")
@fam
def allowance_request_decision(request_id):
    if not can_manage_finances():
        return err("Only a Parent or the family owner can decide allowance requests", 403)
    row = AllowanceRequest.query.filter_by(id=request_id, family_id=g.f.id).first_or_404()
    if row.status != "pending":
        return err("This request has already been resolved", 409)
    d = body(); decision = d.get("decision")
    response = d.get("response") if isinstance(d.get("response"), str) else ""
    if decision not in ("approve", "reject"):
        return err("Choose approve or reject")
    if decision == "approve":
        if row.request_type == "limit":
            allocation = MemberAllocation.query.filter_by(id=row.allocation_id, family_id=g.f.id, member_id=row.member_id).first()
            if not allocation:
                return err("The spending limit for this request no longer exists", 409)
            allocation.amount += row.amount
        else:
            try:
                source_id = int(d.get("from_wallet_id")); target_id = row.target_wallet_id
                transfer_date = pdate(d.get("date") or app_today().isoformat())
            except (ValueError, TypeError) as e:
                return err(str(e) or "Choose source and destination wallets")
            source = Wallet.query.filter_by(id=source_id, user_id=g.u.id, archived=False).first()
            target = Wallet.query.filter_by(id=target_id, user_id=row.member_id, archived=False).first()
            if not source or not target or source.id == target.id:
                return err("Choose your active source wallet and the member's active allowance wallet")
            problem = overdraft_error(source.id, row.amount)
            if problem:
                return err(problem)
            transfer = WalletTransfer(family_id=g.f.id, user_id=g.u.id, from_wallet_id=source.id,
                                      to_wallet_id=target.id, amount=row.amount, fee=0, date=transfer_date,
                                      note=f"Allowance for {User.query.get(row.member_id).name}: {row.reason[:140]}",
                                      request_key=f"allowance-request-{row.id}")
            db.session.add(transfer); db.session.flush(); row.transfer_id = transfer.id
    row.status = "approved" if decision == "approve" else "rejected"
    row.response = response.strip()[:200]; row.resolved_by = g.u.id; row.resolved_at = datetime.utcnow()
    db.session.commit()
    return jsonify(ok=1, status=row.status, transfer_id=row.transfer_id)


@app.post("/api/family/allowance-requests/<int:request_id>/cancel")
@fam
def allowance_request_cancel(request_id):
    row = AllowanceRequest.query.filter_by(id=request_id, family_id=g.f.id, member_id=g.u.id).first_or_404()
    if row.status != "pending":
        return err("Only pending requests can be canceled", 409)
    row.status = "canceled"; row.resolved_at = datetime.utcnow(); db.session.commit()
    return jsonify(ok=1)


@app.get("/api/family/members/<int:user_id>/financials")
@fam
def member_financials(user_id):
    member=User.query.filter_by(id=user_id,family_id=g.f.id).first_or_404()
    if member.id!=g.u.id and not can_manage_finances():return err("You can only view your own financial overview",403)
    today=app_today()
    try:
        year=int(request.args.get("year",today.year));month=int(request.args.get("month",today.month))
        if year<2000 or year>today.year+1 or month<1 or month>12: raise ValueError
        start=date(year,month,1);end=date(year+(month==12),month%12+1,1)
    except (TypeError,ValueError):return err("Choose a valid month and year")
    q=Tx.query.filter(Tx.family_id==g.f.id,Tx.status=="approved",Tx.kind=="expense",Tx.date>=start,Tx.date<end,Tx.responsible_id==member.id)
    rows=q.order_by(Tx.date.desc(),Tx.id.desc()).limit(100).all()
    allocations=MemberAllocation.query.filter_by(family_id=g.f.id,member_id=member.id).all()
    cats={category:amount for category,amount in db.session.query(Tx.category,db.func.sum(Tx.amount)).filter(Tx.family_id==g.f.id,Tx.status=="approved",Tx.kind=="expense",Tx.date>=start,Tx.date<end,Tx.responsible_id==member.id).group_by(Tx.category).all()}
    trend=[{"date":day.isoformat(),"amount":amount} for day,amount in db.session.query(Tx.date,db.func.sum(Tx.amount)).filter(Tx.family_id==g.f.id,Tx.status=="approved",Tx.kind=="expense",Tx.date>=start,Tx.date<end,Tx.responsible_id==member.id).group_by(Tx.date).order_by(Tx.date).all()]
    total=db.session.query(db.func.sum(Tx.amount)).filter(Tx.family_id==g.f.id,Tx.status=="approved",Tx.kind=="expense",Tx.date>=start,Tx.date<end,Tx.responsible_id==member.id).scalar() or ZERO_MONEY
    return jsonify(member={"id":member.id,"name":member.name,"role":"Owner" if member.is_owner else member.role},month={"spent":total,"categories":cats,"trend":trend},allocations=[{"id":a.id,"name":a.name,"kind":a.kind,"amount":a.amount} for a in allocations],transactions=[{"id":r.id,"amount":r.amount,"category":r.category,"note":r.note,"date":r.date.isoformat(),"recorded_by":User.query.get(r.user_id).name if User.query.get(r.user_id) else "Former member"} for r in rows])


@app.get("/api/family/financial-overview")
@fam
def family_financial_overview():
    if not can_manage_finances(): return err("Only a Parent or family owner can view family spending comparisons", 403)
    today=app_today()
    try:
        year=int(request.args.get("year",today.year));month=int(request.args.get("month",today.month))
        if year<2000 or year>today.year+1 or month<1 or month>12:raise ValueError
        start=date(year,month,1);end=date(year+(month==12),month%12+1,1)
    except (TypeError,ValueError):return err("Choose a valid month and year")
    expenses=Tx.query.filter(Tx.family_id==g.f.id,Tx.kind=="expense",Tx.status=="approved",Tx.date>=start,Tx.date<end).all()
    users=User.query.filter_by(family_id=g.f.id).order_by(User.id).all()
    names={u.id:u.name for u in users};spent={u.id:ZERO_MONEY for u in users};shared=ZERO_MONEY
    for row in expenses:
        responsible=row.responsible_id
        if responsible in spent:spent[responsible]+=row.amount
        else:shared+=row.amount
    members=[]
    for u in users:
        allocations=MemberAllocation.query.filter_by(family_id=g.f.id,member_id=u.id,kind="budget").all()
        assigned=sum(a.amount for a in allocations if (not a.end_date or a.end_date>=start) and a.start_date<end)
        amount=spent[u.id]
        members.append({"id":u.id,"name":u.name,"role":"Owner" if u.is_owner else u.role,"budget":round(assigned,2),"spent":round(amount,2),"remaining":round(assigned-amount,2),"percent":round(amount*100/assigned) if assigned else 0})
    total=sum(r.amount for r in expenses)
    attributed=sum(spent.values())
    return jsonify(period={"year":year,"month":month},total=round(total,2),member_total=round(attributed,2),shared=round(shared,2),members=members)


@app.post("/api/invite")
@fam
def invite():
    if not g.u.is_owner:
        return err("Only the family owner can invite members", 403)
    data = body()
    raw_email = data.get("email", "")
    email = raw_email.strip().lower() if isinstance(raw_email, str) else ""
    if len(email) > 200 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        return err("Enter a valid email")
    role = data.get("role", "Member")
    if role not in FAMILY_ROLES:
        return err("Choose Parent or Member")
    rate_block = consume_rate_limit("invite-owner", g.u.id, *INVITE_OWNER_LIMIT)
    if not rate_block:
        rate_block = consume_rate_limit("invite-recipient", email, *INVITE_RECIPIENT_LIMIT)
    if rate_block:
        return rate_limited(rate_block)
    now = datetime.utcnow()
    used = User.query.filter_by(family_id=g.f.id).count() + Invite.query.filter_by(
        family_id=g.f.id, accepted_at=None, revoked_at=None
    ).filter(db.or_(Invite.expires_at.is_(None), Invite.expires_at > now)).count()
    if used >= LIMIT[g.f.plan]:
        return err(f"{g.f.plan.title()} plan allows up to {LIMIT[g.f.plan]} members. Upgrade for more.")
    u = User.query.filter_by(email=email).first()
    if u and u.family_id == g.f.id:
        return err("That person is already in this family")
    if u:
        return err("That person is already in a family")
    pending = Invite.query.filter_by(family_id=g.f.id, email=email, accepted_at=None, revoked_at=None).filter(
        db.or_(Invite.expires_at.is_(None), Invite.expires_at > now)
    ).first()
    if pending:
        return err("An invitation is already pending for that email")
    inv = Invite(family_id=g.f.id, email=email, role=role, inviter_id=g.u.id,
                 expires_at=datetime.utcnow() + timedelta(days=7))
    db.session.add(inv)
    db.session.flush()
    inv.token_nonce = secrets.token_urlsafe(24)
    raw = invite_ser.dumps({"id": inv.id, "nonce": inv.token_nonce})
    inv.token_hash = hashlib.sha256(raw.encode()).hexdigest()
    try:
        link = invitation_link(inv)
        db.session.commit()
    except (RuntimeError, ValueError) as exc:
        db.session.rollback()
        app.logger.error("Could not generate invitation URL (%s)", type(exc).__name__)
        return err("Invitation URL is not configured correctly. Update APP_BASE_URL and try again.", 503)
    delivery = send_and_record_invitation(inv, link)
    return jsonify(ok=1, invitation={"id": inv.id, "email": email, "status": "pending",
                                     "role": inv.role, "expires": inv.expires_at.isoformat(),
                                     "link": link, "delivery": delivery})


@app.get("/api/invitations/<token>")
def invitation_info(token):
    inv = invitation_from_token(token)
    if not inv or inv.revoked_at or inv.accepted_at or (inv.expires_at and inv.expires_at <= datetime.utcnow()):
        return err("This invitation is invalid, expired, or no longer available", 404)
    family = db.session.get(Family, inv.family_id)
    inviter = db.session.get(User, inv.inviter_id) if inv.inviter_id else None
    return jsonify(email=inv.email, family=family.name if family else "",
                   inviter=inviter.name if inviter else None,
                   expires=inv.expires_at.isoformat() if inv.expires_at else None)


@app.post("/api/invitations/<token>/accept")
@auth
def accept_invitation(token):
    inv = invitation_from_token(token)
    if not inv:
        return err("This invitation is invalid, expired, or no longer available", 404)
    if g.u.email.lower() != inv.email.lower():
        return err("Sign in with the email address this invitation was sent to", 403)
    if inv.accepted_at:
        if g.u.family_id == inv.family_id:
            return jsonify(ok=1, already_accepted=True)
        return err("This invitation is invalid, expired, or no longer available", 404)
    if inv.revoked_at or (inv.expires_at and inv.expires_at <= datetime.utcnow()):
        return err("This invitation is invalid, expired, or no longer available", 404)
    if g.u.family_id:
        return err("You already belong to a family", 409)
    family = db.session.get(Family, inv.family_id)
    sync_family_subscription(family)
    used = User.query.filter_by(family_id=inv.family_id).count()
    if not family or used >= LIMIT.get(family.plan, LIMIT["free"]):
        return err("This family has reached its member limit", 409)
    g.u.family_id, g.u.role = inv.family_id, inv.role or "Member"
    inv.accepted_at = datetime.utcnow()
    db.session.commit()
    return jsonify(ok=1)


@app.post("/api/invitations/<int:i>/revoke")
@fam
def revoke_invitation(i):
    if not g.u.is_owner:
        return err("Only the family owner can cancel invitations", 403)
    inv = Invite.query.filter_by(id=i, family_id=g.f.id, accepted_at=None).first_or_404()
    inv.revoked_at = datetime.utcnow()
    db.session.commit()
    return jsonify(ok=1)


@app.post("/api/invitations/<int:i>/resend")
@fam
def resend_invitation(i):
    if not g.u.is_owner:
        return err("Only the family owner can resend invitations", 403)
    inv = Invite.query.filter_by(id=i, family_id=g.f.id, accepted_at=None, revoked_at=None).first_or_404()
    rate_block = consume_rate_limit("invite-owner", g.u.id, *INVITE_OWNER_LIMIT)
    if not rate_block:
        rate_block = consume_rate_limit("invite-recipient", inv.email, *INVITE_RECIPIENT_LIMIT)
    if rate_block:
        return rate_limited(rate_block)
    if inv.delivery_attempted_at and inv.delivery_attempted_at > datetime.utcnow() - timedelta(minutes=1):
        return err("This invitation was just emailed. Wait a minute before resending.", 429)
    inv.expires_at = datetime.utcnow() + timedelta(days=7)
    inv.token_nonce = secrets.token_urlsafe(24)
    replacement = invite_ser.dumps({"id": inv.id, "nonce": inv.token_nonce})
    inv.token_hash = hashlib.sha256(replacement.encode()).hexdigest()
    try:
        link = invitation_link(inv)
        db.session.commit()
    except (RuntimeError, ValueError):
        db.session.rollback()
        return err("Invitation URL is not configured correctly. Update APP_BASE_URL and try again.", 503)
    delivery = send_and_record_invitation(inv, link)
    return jsonify(ok=1, link=link, expires=inv.expires_at.isoformat(), delivery=delivery)


@app.post("/api/upgrade")
@fam
def upgrade():
    return err("Premium checkout must be started from /api/subscriptions/checkout", 410)


@app.post("/api/downgrade")
@fam
def downgrade():
    return err("Manage cancellation from /api/subscriptions/cancel", 410)


@app.post("/api/subscriptions/checkout")
@fam
def checkout():
    if not g.u.is_owner:
        return err("Only the family owner can manage billing", 403)
    d = body()
    period = d.get("period")
    if period not in ("monthly", "annual"):
        return err("Choose monthly or annual billing")
    mode = configured_payment_mode()
    if mode not in ("demo", "live"):
        return err("Subscription checkout is disabled. Set PAYMENT_MODE=demo for an isolated demo or configure PAYMENT_MODE=live with PayMongo.", 503)
    action = d.get("action", "purchase")
    if action not in ("purchase", "renew"):
        return err("Choose purchase or renewal")
    amount = 99 if period == "monthly" else 999
    if mode == "demo":
        method = d.get("payment_method")
        if method not in ("gcash", "maya", "card"):
            return err("Choose GCash, Maya, or a simulated card")
        key = d.get("idempotency_key")
        key = key.strip()[:100] if isinstance(key, str) else ""
        if not key:
            key = secrets.token_urlsafe(24)
        prior = SubscriptionPayment.query.filter_by(idempotency_key=key, family_id=g.f.id).first()
        if prior:
            return jsonify(ok=1, mode="demo", payment_id=prior.id, subscription_id=prior.subscription_id,
                           amount=prior.amount, currency=prior.currency, reference=prior.reference,
                           status=prior.status, payment_method=prior.payment_method)
        pending = (SubscriptionPayment.query.join(Subscription, Subscription.id == SubscriptionPayment.subscription_id)
                   .filter(SubscriptionPayment.family_id == g.f.id, SubscriptionPayment.payment_mode == "demo",
                           SubscriptionPayment.status == "pending")
                   .order_by(SubscriptionPayment.id.desc()).first())
        if pending:
            pending_sub = db.session.get(Subscription, pending.subscription_id)
            if pending_sub and pending_sub.period == period and pending.payment_method == method:
                return jsonify(ok=1, mode="demo", payment_id=pending.id, subscription_id=pending.subscription_id,
                               amount=pending.amount, currency=pending.currency, reference=pending.reference,
                               status=pending.status, payment_method=pending.payment_method, resumed=True)
            return err("A simulated payment is already pending. Complete or cancel it before starting another.", 409)
        active = Subscription.query.filter_by(family_id=g.f.id).order_by(Subscription.id.desc()).all()
        current = next((s for s in active if subscription_entitled(s, "demo")), None)
        if current and action != "renew":
            return err("Your family already has active Premium. Choose Renew subscription.", 409)
        sub = Subscription(family_id=g.f.id, owner_id=g.u.id, plan="premium", period=period,
                           amount=amount, status="pending_payment", payment_method=method,
                           payment_mode="demo", renewal_preference=False)
        db.session.add(sub)
        db.session.flush()
        reference = f"GST-DEMO-{app_today():%Y%m%d}-{secrets.token_hex(5).upper()}"
        payment = SubscriptionPayment(subscription_id=sub.id, family_id=g.f.id, amount=amount,
            payment_method=method, reference=reference, idempotency_key=key,
            status="pending", payment_mode="demo")
        db.session.add(payment)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            prior = SubscriptionPayment.query.filter_by(idempotency_key=key, family_id=g.f.id).first()
            if not prior:
                return err("Checkout could not be started. Please try again.", 409)
            payment = prior
        return jsonify(ok=1, mode="demo", payment_id=payment.id, subscription_id=payment.subscription_id,
                       amount=payment.amount, currency=payment.currency, reference=payment.reference,
                       status=payment.status, payment_method=payment.payment_method)
    method = d.get("payment_method")
    idem = d.get("idempotency_key") if isinstance(d.get("idempotency_key"), str) else ""
    idem = idem.strip()[:100] or secrets.token_urlsafe(24)
    if method not in ("card", "paymaya", "maya"):
        return err("Choose a supported payment method")
    if not os.environ.get("PAYMENT_PUBLIC_KEY"):
        return err("PayMongo public key is not configured. No payment was created.", 503)
    plan_id = os.environ.get("PAYMONGO_PLAN_MONTHLY_ID" if period == "monthly" else "PAYMONGO_PLAN_ANNUAL_ID", "")
    if not plan_id:
        return err("PayMongo plan IDs are not configured. Create the test plans and add their IDs before checkout.", 503)
    try:
        plan = paymongo_request("GET", f"/subscriptions/plans/{plan_id}").get("data", {}).get("attributes", {})
        expected_intervals = {"monthly": {"monthly", "month"}, "annual": {"yearly", "year"}}
        if (plan.get("currency") != "PHP" or plan.get("amount") != amount * 100
                or plan.get("interval") not in expected_intervals[period]
                or plan.get("interval_count", 1) != 1):
            return err("The configured PayMongo plan does not match this Gastos price. Checkout was not started.", 503)
        active = next((s for s in Subscription.query.filter_by(family_id=g.f.id).order_by(Subscription.id.desc()).all()
                       if subscription_entitled(s, "live")), None)
        if active and (action != "renew" or mode == "live"):
            return err("This family already has an active Premium subscription", 409)
        pending = Subscription.query.filter(
            Subscription.family_id == g.f.id,
            Subscription.status.in_(("pending_payment", "incomplete")),
        ).order_by(Subscription.id.desc()).first()
        if pending:
            if pending.period != period or pending.payment_method != method or not pending.provider_reference or not pending.payment_intent_id:
                return err("A payment is already awaiting completion. Finish or cancel it before starting another.", 409)
            provider_subscription = paymongo_request("GET", f"/subscriptions/{pending.provider_reference}").get("data", {})
            pi = paymongo_request("GET", f"/payment_intents/{pending.payment_intent_id}").get("data", {}).get("attributes", {})
            attributes = provider_subscription.get("attributes", {})
            apply_subscription_status(pending, attributes.get("status", pending.status))
            db.session.commit()
            if attributes.get("status") != "incomplete":
                return err("The previous payment attempt is no longer available. Please start checkout again.", 409)
            local_subscription = pending
            client_key = pi.get("client_key")
        else:
            family = db.session.get(Family, g.f.id)
            if not family.paymongo_customer_id:
                name_parts = (g.u.name or "Gastos Member").split(maxsplit=1)
                customer = paymongo_request("POST", "/customers", {"data": {"attributes": {
                    "first_name": name_parts[0][:120], "last_name": name_parts[1][:120] if len(name_parts) > 1 else "",
                    "email": g.u.email,
                }}}, f"gastos-family-customer-{family.id}").get("data", {})
                family.paymongo_customer_id = customer.get("id")
                if not family.paymongo_customer_id:
                    raise PayMongoError()
                db.session.commit()
            local_subscription = Subscription(family_id=family.id, owner_id=g.u.id, plan="premium", period=period,
                                              amount=amount, status="pending_payment", payment_method=method,
                                              payment_mode="live", renewal_preference=True)
            db.session.add(local_subscription)
            db.session.commit()
            result = paymongo_request("POST", "/subscriptions", {"data": {"attributes": {
                "plan_id": plan_id, "customer_id": family.paymongo_customer_id,
            }}}, f"gastos-subscription-{local_subscription.id}").get("data", {})
            attributes = result.get("attributes", {})
            invoice = attributes.get("latest_invoice", {})
            payment_intent_id = (invoice.get("payment_intent") or {}).get("id")
            if not result.get("id") or not payment_intent_id:
                raise PayMongoError()
            local_subscription.provider_reference = result["id"]
            local_subscription.payment_intent_id = payment_intent_id
            apply_subscription_status(local_subscription, attributes.get("status", "incomplete"))
            db.session.commit()
            pi = paymongo_request("GET", f"/payment_intents/{payment_intent_id}").get("data", {}).get("attributes", {})
            client_key = pi.get("client_key")
        if not client_key:
            return err("PayMongo did not return a client payment token. No payment was confirmed.", 502)
        local_payment = SubscriptionPayment.query.filter_by(subscription_id=local_subscription.id).order_by(SubscriptionPayment.id.desc()).first()
        if not local_payment:
            db.session.add(SubscriptionPayment(subscription_id=local_subscription.id, family_id=g.f.id,
                amount=amount, payment_method=method, reference=local_subscription.payment_intent_id,
                idempotency_key=idem, status="pending", payment_mode="live"))
            db.session.commit()
        try:
            return_url = public_app_link({"payment": str(local_subscription.id)})
        except (RuntimeError, ValueError):
            return err("APP_BASE_URL must be a reachable HTTPS address before payment checkout.", 503)
        return jsonify(ok=1, mode="live", subscription_id=local_subscription.id,
                       payment_intent_id=local_subscription.payment_intent_id,
                       client_key=client_key, public_key=os.environ["PAYMENT_PUBLIC_KEY"],
                       payment_method=method, amount=amount, currency="PHP", return_url=return_url)
    except PayMongoError as exc:
        db.session.rollback()
        failed_local = locals().get("local_subscription")
        if failed_local and failed_local.id:
            failed_local = db.session.get(Subscription, failed_local.id)
            if failed_local and not failed_local.provider_reference:
                failed_local.status = "failed"
                db.session.commit()
        app.logger.error("PayMongo checkout request failed (HTTP %s)", exc.status or "network")
        return err("PayMongo could not start checkout. Confirm Subscriptions is enabled for this test account and try again.", 503)


def subscription_payment_payload(payment):
    sub = db.session.get(Subscription, payment.subscription_id)
    family = db.session.get(Family, payment.family_id)
    return {"id": payment.id, "subscription_id": payment.subscription_id,
            "family": family.name if family else "Family", "plan": sub.plan if sub else "premium",
            "period": sub.period if sub else "monthly", "amount": payment.amount,
            "currency": payment.currency, "payment_method": payment.payment_method,
            "reference": payment.reference, "status": payment.status,
            "payment_mode": payment.payment_mode, "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
            "created_at": payment.created_at.isoformat() if payment.created_at else None,
            "start_date": sub.start_date.isoformat() if sub and sub.start_date else None,
            "expires_at": sub.expires_at.isoformat() if sub and sub.expires_at else None,
            "demo_test_outcomes": bool(payment.payment_mode == "demo" and APP_ENV in ("development", "test"))}


@app.post("/api/subscriptions/verify")
@fam
def verify_live_subscription_payment():
    if not g.u.is_owner:
        return err("Only the family owner can verify the subscription payment", 403)
    try:
        subscription_id = int(body().get("subscription_id"))
    except (TypeError, ValueError):
        return err("Subscription reference is invalid")
    local = Subscription.query.filter_by(id=subscription_id, family_id=g.f.id, payment_mode="live").first_or_404()
    if not local.provider_reference or not local.payment_intent_id:
        return err("Payment verification is not available for this subscription", 409)
    try:
        pi = paymongo_request("GET", f"/payment_intents/{local.payment_intent_id}").get("data", {}).get("attributes", {})
        remote = paymongo_request("GET", f"/subscriptions/{local.provider_reference}").get("data", {}).get("attributes", {})
    except PayMongoError as exc:
        app.logger.warning("PayMongo payment verification failed (HTTP %s)", exc.status or "network")
        return err("The payment provider could not verify this payment yet. Please retry shortly.", 503)
    if pi.get("livemode") is not None and bool(pi["livemode"]) != os.environ.get("PAYMENT_PROVIDER_SECRET", "").startswith("sk_live_"):
        return err("Payment mode did not match this server", 409)
    provider_status = remote.get("status", local.status)
    if pi.get("status") == "succeeded" and provider_status == "active":
        apply_subscription_status(local, "active")
        payment = SubscriptionPayment.query.filter_by(subscription_id=local.id, status="pending").first()
        if payment:
            payment.status = "succeeded"
            payment.paid_at = datetime.utcnow()
            payment.updated_at = datetime.utcnow()
        db.session.commit()
        return jsonify(ok=1, status="active", payment=subscription_payment_payload(payment) if payment else None)
    if provider_status in ("incomplete_cancelled", "unpaid", "cancelled"):
        apply_subscription_status(local, provider_status)
        pending = SubscriptionPayment.query.filter_by(subscription_id=local.id, status="pending").first()
        if pending:
            pending.status = "failed" if provider_status != "cancelled" else "cancelled"
        db.session.commit()
        return jsonify(ok=1, status=local.status, payment=None)
    return jsonify(ok=1, status="pending", payment=None), 202


@app.post("/api/subscriptions/payments/<int:payment_id>/process")
@fam
def process_demo_subscription_payment(payment_id):
    if not g.u.is_owner:
        return err("Only the family owner can complete subscription checkout", 403)
    if configured_payment_mode() != "demo":
        return err("Simulated payments are disabled in this environment", 403)
    payment = SubscriptionPayment.query.filter_by(id=payment_id, family_id=g.f.id).with_for_update().first_or_404()
    if payment.payment_mode != "demo":
        return err("This is not a simulated payment", 403)
    if payment.status != "pending":
        return jsonify(ok=1, payment=subscription_payment_payload(payment), duplicate=True)
    outcome = body().get("outcome", "success")
    allowed = {"success", "failed", "cancelled", "pending"}
    if not isinstance(outcome, str) or outcome not in allowed:
        return err("Choose a valid demo payment outcome")
    if outcome in ("failed", "pending") and APP_ENV not in ("development", "test"):
        return err("Failure and pending simulations are only available in development/test", 403)
    sub = db.session.query(Subscription).filter_by(id=payment.subscription_id, family_id=g.f.id).with_for_update().first_or_404()
    payment.updated_at = datetime.utcnow()
    sub.updated_at = datetime.utcnow()
    if outcome == "success":
        previous = next((row for row in Subscription.query.filter_by(family_id=g.f.id).order_by(Subscription.id.desc()).all()
                         if row.id != sub.id and subscription_entitled(row, "demo")), None)
        today = app_today()
        start = max(today, previous.expires_at) if previous and previous.expires_at else today
        sub.start_date = start
        sub.expires_at = add_subscription_period(start, sub.period)
        sub.status = "active"
        sub.cancelled_at = None
        sub.renewal_preference = False
        payment.status = "succeeded"
        payment.paid_at = datetime.utcnow()
        g.f.plan = "premium"
    elif outcome == "failed":
        payment.status = "failed"
        sub.status = "failed"
    elif outcome == "cancelled":
        payment.status = "cancelled"
        sub.status = "cancelled"
        sub.cancelled_at = datetime.utcnow()
    else:
        payment.status = "pending"
        sub.status = "pending_payment"
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Simulated subscription payment could not be recorded")
        return err("Payment could not be recorded. You can safely retry checkout.", 500)
    return jsonify(ok=1, payment=subscription_payment_payload(payment))


@app.get("/api/subscriptions/payments")
@fam
def subscription_payment_history():
    rows = SubscriptionPayment.query.filter_by(family_id=g.f.id).order_by(SubscriptionPayment.created_at.desc(),
                                                                        SubscriptionPayment.id.desc()).limit(100).all()
    return jsonify([subscription_payment_payload(row) for row in rows])


@app.get("/api/subscriptions/payments/<int:payment_id>")
@fam
def subscription_payment_receipt(payment_id):
    row = SubscriptionPayment.query.filter_by(id=payment_id, family_id=g.f.id).first_or_404()
    return jsonify({**subscription_payment_payload(row), "demo_notice": ("DEMO PAYMENT — NO ACTUAL MONEY WAS CHARGED"
                  if row.payment_mode == "demo" else None)})


@app.get("/api/subscriptions/status")
@fam
def subscription_status():
    sync_family_subscription(g.f)
    rows = Subscription.query.filter_by(family_id=g.f.id).order_by(Subscription.id.desc()).all()
    local = next((row for row in rows if subscription_entitled(row)), None) or (rows[0] if rows else None)
    if not local:
        return jsonify(status="free", plan="free", payment_mode=configured_payment_mode(), configured_mode=configured_payment_mode(), can_manage=bool(g.u.is_owner),
                       active=False, payments=SubscriptionPayment.query.filter_by(family_id=g.f.id).count(),
                       demo_test_outcomes=bool(configured_payment_mode() == "demo" and APP_ENV in ("development", "test")))
    if local.provider_reference and configured_payment_mode() == "live" and os.environ.get("PAYMENT_PROVIDER_SECRET"):
        try:
            result = paymongo_request("GET", f"/subscriptions/{local.provider_reference}").get("data", {})
            apply_subscription_status(local, result.get("attributes", {}).get("status", local.status))
            db.session.commit()
        except PayMongoError as exc:
            app.logger.warning("PayMongo status refresh failed (HTTP %s)", exc.status or "network")
    return jsonify(status=local.status, plan=g.f.plan, period=local.period, amount=local.amount,
                   active=sync_family_subscription(g.f), owner_id=local.owner_id,
                   start_date=local.start_date.isoformat() if local.start_date else None,
                   expires_at=local.expires_at.isoformat() if local.expires_at else None,
                   cancelled_at=local.cancelled_at.isoformat() if local.cancelled_at else None,
                   renewal_preference=bool(local.renewal_preference), payment_method=local.payment_method,
                   payment_mode=local.payment_mode, configured_mode=configured_payment_mode(), can_manage=bool(g.u.is_owner),
                   billing_history=SubscriptionPayment.query.filter_by(family_id=g.f.id).count(),
                   demo_test_outcomes=bool(configured_payment_mode() == "demo" and APP_ENV in ("development", "test")))


@app.post("/api/subscriptions/cancel")
@fam
def subscription_cancel():
    if not g.u.is_owner:
        return err("Only the family owner can manage billing", 403)
    rows = Subscription.query.filter_by(family_id=g.f.id).order_by(Subscription.id.desc()).all()
    local = next((row for row in rows if subscription_entitled(row)), None) or next(
        (row for row in rows if row.status in ("incomplete", "pending_payment") and row.payment_mode == configured_payment_mode()), None)
    if not local or local.status not in ("active", "past_due", "incomplete", "pending_payment"):
        return err("There is no cancellable subscription", 404)
    if local.payment_mode == "live" and local.provider_reference:
        try:
            paymongo_request("DELETE", f"/subscriptions/{local.provider_reference}")
        except PayMongoError as exc:
            app.logger.error("PayMongo cancellation failed (HTTP %s)", exc.status or "network")
            return err("PayMongo could not cancel the subscription. Please try again.", 503)
    local.status = "cancelled"
    local.cancelled_at = datetime.utcnow()
    local.renewal_preference = False
    local.updated_at = datetime.utcnow()
    pending_payments = SubscriptionPayment.query.filter_by(subscription_id=local.id, status="pending").all()
    for payment in pending_payments:
        payment.status = "cancelled"
    sync_family_subscription(g.f)
    db.session.commit()
    return jsonify(ok=1, status="cancelled", access_until=local.expires_at.isoformat() if local.expires_at else None,
                   active=sync_family_subscription(g.f))


@app.post("/webhooks/paymongo")
def paymongo_webhook():
    webhook_secret = os.environ.get("PAYMONGO_WEBHOOK_SECRET", "")
    api_secret = os.environ.get("PAYMENT_PROVIDER_SECRET", "")
    signature_header = request.headers.get("Paymongo-Signature", "")
    if not webhook_secret or not api_secret:
        return err("Webhook is not configured", 503)
    try:
        parts = dict(piece.strip().split("=", 1) for piece in signature_header.split(",") if "=" in piece)
        timestamp = parts.get("t", "")
        event_time = int(timestamp)
        raw = request.get_data(cache=True, as_text=False)
        if abs(time.time() - event_time) > 300:
            return err("Webhook timestamp is outside the allowed window", 401)
        mode = "li" if api_secret.startswith("sk_live_") else "te"
        supplied = parts.get(mode, "")
        expected = hmac.new(webhook_secret.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
        if not supplied or not hmac.compare_digest(supplied, expected):
            return err("Invalid PayMongo signature", 401)
        envelope = json.loads(raw)
    except (ValueError, TypeError, json.JSONDecodeError):
        return err("Malformed PayMongo webhook", 400)
    event = envelope.get("data", {}) if isinstance(envelope, dict) else {}
    if not isinstance(event, dict):
        return err("Malformed PayMongo event", 400)
    event_id = event.get("id")
    event_attributes = event.get("attributes", {})
    if not isinstance(event_attributes, dict):
        return err("Malformed PayMongo event", 400)
    event_type = event_attributes.get("type", "")
    if event_attributes.get("livemode") is not None and bool(event_attributes.get("livemode")) != api_secret.startswith("sk_live_"):
        return err("Webhook mode does not match this server", 401)
    resource = event_attributes.get("data", {})
    if not isinstance(resource, dict):
        return err("Malformed PayMongo resource", 400)
    resource_attributes = resource.get("attributes", {})
    if not isinstance(resource_attributes, dict):
        return err("Malformed PayMongo resource", 400)
    if not event_id:
        return err("PayMongo event ID is missing", 400)
    if WebhookEvent.query.filter_by(provider_event_id=event_id).first():
        return jsonify(ok=1, duplicate=True)
    subscription_id = (resource_attributes.get("resource_id")
                       if event_type.startswith("subscription.invoice.") else resource.get("id"))
    local = Subscription.query.filter_by(provider_reference=subscription_id).first() if subscription_id else None
    try:
        if local:
            provider_status = {
                "subscription.activated": "active",
                "subscription.past_due": "past_due",
                "subscription.unpaid": "unpaid",
                "subscription.invoice.paid": "active",
                "subscription.invoice.payment_failed": "past_due",
            }.get(event_type)
            if event_type == "subscription.updated":
                provider_status = resource_attributes.get("status")
            if provider_status:
                prior_expiry = local.expires_at
                apply_subscription_status(local, provider_status)
                payment = SubscriptionPayment.query.filter_by(subscription_id=local.id, status="pending").order_by(SubscriptionPayment.id.desc()).first()
                if provider_status == "active":
                    if payment:
                        payment.status = "succeeded"
                        payment.paid_at = datetime.utcnow()
                        payment.updated_at = datetime.utcnow()
                    elif event_type == "subscription.invoice.paid":
                        paid_cents = resource_attributes.get("amount")
                        paid_amount = int(round(paid_cents / 100)) if isinstance(paid_cents, (int, float)) else local.amount
                        db.session.add(SubscriptionPayment(subscription_id=local.id, family_id=local.family_id,
                            amount=paid_amount, currency=resource_attributes.get("currency", "PHP"),
                            payment_method=local.payment_method or "card", reference=f"GST-PAYMONGO-{event_id}"[:80],
                            status="succeeded", payment_mode="live", paid_at=datetime.utcnow()))
                    if event_type == "subscription.invoice.paid" and prior_expiry:
                        local.start_date = prior_expiry
                        local.expires_at = add_subscription_period(prior_expiry, local.period)
                elif provider_status in ("past_due", "unpaid", "incomplete_cancelled") and payment:
                    payment.status = "failed"
                    payment.updated_at = datetime.utcnow()
        db.session.add(WebhookEvent(provider_event_id=event_id))
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("PayMongo webhook processing failed")
        return err("Webhook processing failed", 500)
    return jsonify(ok=1)


def num(v):
    try:
        x = Decimal(str(v)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        x = ZERO_MONEY
    if not x.is_finite() or x <= ZERO_MONEY:
        raise ValueError("Enter an amount greater than 0")
    if x > Decimal("1000000000"):
        raise ValueError("Enter an amount up to ₱1,000,000,000")
    return x


def nonnegative_num(v):
    try:
        x = Decimal(str(v)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Enter an opening balance of zero or more")
    if not x.is_finite() or x < ZERO_MONEY:
        raise ValueError("Enter an opening balance of zero or more")
    if x > Decimal("1000000000"):
        raise ValueError("Enter an amount up to ₱1,000,000,000")
    return x


def account_snapshot(family_id):
    accounts = Account.query.filter_by(family_id=family_id).order_by(Account.id).all()
    balances = {a.id: a.opening_balance or 0 for a in accounts}
    for row in Tx.query.filter_by(family_id=family_id, status="approved"):
        if row.account_id in balances:
            balances[row.account_id] += row.amount if row.kind == "income" else -row.amount
    for transfer in Transfer.query.filter_by(family_id=family_id):
        if transfer.from_account_id in balances:
            balances[transfer.from_account_id] -= transfer.amount
        if transfer.to_account_id in balances:
            balances[transfer.to_account_id] += transfer.amount
    return [{"id": a.id, "name": a.name, "kind": a.kind,
             "opening_balance": a.opening_balance or 0,
             "balance": round(balances[a.id], 2)} for a in accounts]


def default_account(family_id):
    account = Account.query.filter_by(family_id=family_id).order_by(Account.id).first()
    if not account:
        account = Account(family_id=family_id, name="Family cash", kind="Cash", opening_balance=0)
        db.session.add(account)
        db.session.flush()
    return account


def account_for_family(family_id, value):
    try:
        account_id = int(value)
    except (TypeError, ValueError):
        return None
    return Account.query.filter_by(id=account_id, family_id=family_id).first()


def needs_approval(kind):
    """Premium families: expenses logged by non-owners wait for the owner's approval."""
    return premium() and not g.u.is_owner and kind == "expense"


def apply_receipt(row, d):
    """Set or clear row.receipt_data from the request; returns an error message or None."""
    if "receipt_data" not in d:
        return None
    value = d["receipt_data"]
    if value == "":
        row.receipt_data = None
        return None
    if not premium():
        return "Receipt scanning is a Premium feature"
    problem = image_data_url(value) if isinstance(value, str) else "The receipt photo format is invalid"
    if problem:
        return problem
    row.receipt_data = value
    return None


def pdate(s):
    try:
        return date.fromisoformat(s) if s else app_today()
    except (TypeError, ValueError):
        raise ValueError("Enter a valid date")


def num0(v):
    """Like num(), but 0 is allowed (opening balances and balance corrections)."""
    try:
        x = Decimal(str(v)).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Enter a valid amount")
    if not x.is_finite() or x < ZERO_MONEY:
        raise ValueError("Enter an amount of 0 or more")
    if x > Decimal("1000000000"):
        raise ValueError("Enter an amount up to ₱1,000,000,000")
    return x


def wallet_from(d, owner_id):
    """The wallet_id sent with a transaction: (id or None, error or None). It must be one of the owner's own wallets."""
    raw = d.get("wallet_id")
    if raw in (None, ""):
        return None, None
    try:
        wid = int(raw)
    except (TypeError, ValueError):
        return None, "Choose one of your own wallets"
    if not Wallet.query.filter_by(id=wid, user_id=owner_id).first():
        return None, "Choose one of your own wallets"
    return wid, None


def overdraft_error(wallet_id, amount, skip_tx_id=None):
    wallet = db.session.get(Wallet, wallet_id) if wallet_id else None
    if not wallet or is_credit(wallet):
        return None
    q = db.session.query(Tx.kind, db.func.sum(Tx.amount)).filter(
        Tx.wallet_id == wallet.id, Tx.user_id == wallet.user_id, Tx.status == "approved")
    if skip_tx_id:
        q = q.filter(Tx.id != skip_tx_id)
    totals = {kind: total or ZERO_MONEY for kind, total in q.group_by(Tx.kind)}
    flow = wallet_sums(user_id=g.u.id).get(wallet.id, {})
    balance = (wallet.opening_balance or ZERO_MONEY) + totals.get("income", ZERO_MONEY) - totals.get("expense", ZERO_MONEY)
    balance += flow.get("transfer_in", ZERO_MONEY) - flow.get("transfer_out", ZERO_MONEY) + flow.get("adjustment", ZERO_MONEY)
    if amount <= balance:
        return None
    return (f"{wallet.name} only has ₱{max(balance, 0):,.2f}. Lower the amount, choose another wallet, "
            f"or adjust the wallet's balance first.")


def tx_row(r, members, wallet_names):
    responsible_id = r.responsible_id
    return {"id": r.id, "kind": r.kind, "amount": r.amount, "category": r.category,
            "note": r.note, "date": r.date.isoformat(), "member": members.get(responsible_id, "Shared household"),
            "recorded_by": members.get(r.user_id, "Former family member"), "responsible_id": responsible_id,
            "status": r.status, "has_receipt": bool(r.receipt_data),
            "wallet_id": r.wallet_id if r.wallet_id in wallet_names else None, "wallet": wallet_names.get(r.wallet_id),
            "mine": r.user_id == g.u.id, "can_edit": bool(g.u.is_owner or r.user_id == g.u.id)}


@app.route("/api/transactions", methods=["GET", "POST"])
@fam
def txs():
    if request.method == "POST":
        d = body()
        try:
            amt = num(d.get("amount"))
            tx_date = pdate(d.get("date"))
        except ValueError as e:
            return err(str(e))
        if d.get("kind") not in ("income", "expense"):
            return err("Choose income or expense")
        kind = d["kind"]
        category = d.get("category") if isinstance(d.get("category"), str) else "Other"
        note = d.get("note") if isinstance(d.get("note"), str) else ""
        if kind == "income":
            source = d.get("source") if isinstance(d.get("source"), str) else ""
            if source.strip():
                note = " · ".join(x for x in (f"Source: {source.strip()}", note.strip()) if x)[:200]
        new_income_wallet = None
        if kind == "income" and d.get("wallet_id") == "new":
            wallet_kind = d.get("new_wallet_kind", "cash")
            if wallet_kind not in ("cash", "bank", "ewallet"):
                return err("Choose cash, bank account, or e-wallet for the new destination")
            if Wallet.query.filter_by(user_id=g.u.id, archived=False).count() >= MAX_WALLETS:
                return err(f"An account can have up to {MAX_WALLETS} wallets")
            try:
                new_income_wallet = Wallet(user_id=g.u.id, kind=wallet_kind,
                    **parse_wallet({"name": d.get("new_wallet_name", ""), "bank": d.get("new_wallet_bank", ""),
                                    "opening_balance": 0}, wallet_kind))
            except ValueError as e:
                return err(str(e))
            db.session.add(new_income_wallet)
            db.session.flush()
            wallet_id, problem = new_income_wallet.id, None
        else:
            wallet_id, problem = wallet_from(d, g.u.id)
        if kind == "income" and not problem and not wallet_id:
            return err("Choose a destination wallet for this income")
        if kind == "income" and not problem and wallet_id and not Wallet.query.filter_by(id=wallet_id,user_id=g.u.id,archived=False).first():
            return err("Choose one of your active wallets")
        responsible_id = d.get("responsible_id", g.u.id)
        try:
            responsible_id = int(responsible_id)
        except (TypeError, ValueError):
            return err("Choose a family member for this expense")
        if responsible_id != g.u.id and not can_manage_finances():
            return err("Only a Parent or the family owner can record expenses for another member", 403)
        if not User.query.filter_by(id=responsible_id, family_id=g.f.id).first():
            return err("Choose a current family member")
        if not problem and kind == "expense" and not needs_approval(kind):
            problem = overdraft_error(wallet_id, amt)
        if problem:
            return err(problem)
        row = Tx(family_id=g.f.id, user_id=g.u.id, responsible_id=responsible_id, kind=kind, amount=amt,
                 category=(category or "Other")[:60], note=note[:200], date=tx_date,
                 status="pending" if needs_approval(kind) else "approved", wallet_id=wallet_id)
        problem = apply_receipt(row, d)
        if problem:
            return err(problem)
        db.session.add(row)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Transaction creation failed")
            return err("Could not save this transaction. Please refresh and try again.", 500)
        return jsonify(ok=1, status=row.status)
    rows = Tx.query.filter_by(family_id=g.f.id)
    start_raw, end_raw = request.args.get("start"), request.args.get("end")
    try:
        start_date = date.fromisoformat(start_raw) if start_raw else None
        end_date = date.fromisoformat(end_raw) if end_raw else None
        if start_date and end_date and start_date > end_date: raise ValueError
        if start_date: rows = rows.filter(Tx.date >= start_date)
        if end_date: rows = rows.filter(Tx.date <= end_date)
    except ValueError:
        return err("Choose valid start and end dates")
    if request.args.get("month") or request.args.get("year"):
        try:
            year = int(request.args.get("year", app_today().year)); month = int(request.args.get("month", app_today().month))
            if year < 2000 or year > app_today().year + 1 or month < 1 or month > 12: raise ValueError
            period_start = date(year, month, 1)
            period_end = date(year + (month == 12), month % 12 + 1, 1)
            rows = rows.filter(Tx.date >= period_start, Tx.date < period_end)
        except (TypeError, ValueError):
            return err("Choose a valid month and year")
    kind = request.args.get("kind")
    status = request.args.get("status")
    category = request.args.get("category")
    member_id = request.args.get("member_id", type=int)
    wallet_raw = request.args.get("wallet_id")
    wallet_id = None
    if wallet_raw and wallet_raw != "none":
        try:
            wallet_id = int(wallet_raw)
        except (TypeError, ValueError):
            return err("Choose a valid wallet")
    if kind in ("income", "expense"): rows = rows.filter(Tx.kind == kind)
    if status in ("approved", "pending", "rejected"): rows = rows.filter(Tx.status == status)
    if category: rows = rows.filter(Tx.category == category[:60])
    if member_id:
        if not User.query.filter_by(id=member_id, family_id=g.f.id).first(): return err("Family member not found", 404)
        rows = rows.filter(Tx.responsible_id == member_id)
    if wallet_raw == "none":
        rows = rows.filter(Tx.wallet_id.is_(None))
    elif wallet_id is not None:
        wallet = Wallet.query.filter_by(id=wallet_id, user_id=g.u.id).first()
        if not wallet: return err("Wallet not found", 404)
        rows = rows.filter(Tx.wallet_id == wallet_id)
    rows = rows.order_by(Tx.date.desc(), Tx.id.desc()).limit(500)
    members = {u.id: u.name for u in User.query.filter_by(family_id=g.f.id)}
    wallet_names = {w.id: w.name for w in Wallet.query.filter_by(user_id=g.u.id)}
    return jsonify([tx_row(r, members, wallet_names) for r in rows])


@app.route("/api/transactions/<int:i>", methods=["GET", "PUT", "DELETE"])
@fam
def tx_detail(i):
    row = Tx.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    if request.method == "GET":
        if not can_manage_finances() and row.user_id != g.u.id:
            return err("Members can only view their own transaction details", 403)
    elif not g.u.is_owner and row.user_id != g.u.id:
        return err("Members can only edit or delete their own transactions", 403)
    if request.method == "DELETE":
        try:
            audit=WalletReclassification.query.filter_by(transaction_id=row.id,status="active").first()
            if audit:
                wallet=Wallet.query.filter_by(id=audit.wallet_id,user_id=row.user_id).first()
                if wallet: wallet.opening_balance=(wallet.opening_balance or ZERO_MONEY)+audit.amount
                audit.status="voided"
            db.session.delete(row)
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Transaction deletion failed")
            return err("Could not delete this transaction. Please refresh and try again.", 500)
        return jsonify(ok=1)
    if request.method == "PUT":
        d = body()
        audit=WalletReclassification.query.filter_by(transaction_id=row.id,status="active").first()
        old_amount=row.amount
        if audit and (d.get("kind")!="income" or ("wallet_id" in d and str(d.get("wallet_id"))!=str(audit.wallet_id))):
            return err("A reclassified opening balance must stay as income in its original wallet. Delete it to reverse the correction.")
        try:
            row.amount = num(d.get("amount"))
            row.date = pdate(d.get("date"))
        except ValueError as e:
            return err(str(e))
        if d.get("kind") not in ("income", "expense"):
            return err("Choose income or expense")
        category = d.get("category") if isinstance(d.get("category"), str) else "Other"
        note = d.get("note") if isinstance(d.get("note"), str) else ""
        row.kind, row.category, row.note = d["kind"], (category or "Other")[:60], note[:200]
        if row.kind == "income":
            source=d.get("source") if isinstance(d.get("source"),str) else ""
            if source.strip():row.note=" · ".join(x for x in (f"Source: {source.strip()}",note.strip()) if x)[:200]
        if "responsible_id" in d:
            try:
                responsible_id = int(d["responsible_id"])
            except (TypeError, ValueError):
                return err("Choose a family member")
            if responsible_id != g.u.id and not can_manage_finances():
                return err("Only a Parent or the family owner can assign another family member", 403)
            if not User.query.filter_by(id=responsible_id, family_id=g.f.id).first():
                return err("Choose a current family member")
            row.responsible_id = responsible_id
        if "wallet_id" in d:
            wallet_id, problem = wallet_from(d, row.user_id)
            if problem:
                db.session.rollback()
                return err(problem)
            row.wallet_id = wallet_id
        if row.kind == "income" and not row.wallet_id:
            db.session.rollback()
            return err("Choose a destination wallet for this income")
        if row.kind == "income" and row.wallet_id and not Wallet.query.filter_by(
                id=row.wallet_id,user_id=row.user_id,archived=False).first():
            db.session.rollback()
            return err("Choose one of your active wallets")
        row.status = "pending" if needs_approval(row.kind) else "approved"
        if audit:
            wallet=Wallet.query.filter_by(id=audit.wallet_id,user_id=row.user_id).first()
            if not wallet:
                db.session.rollback();return err("The original wallet is unavailable")
            if row.amount>(wallet.opening_balance or ZERO_MONEY)+old_amount:
                db.session.rollback();return err("The revised income exceeds the remaining opening funds")
            wallet.opening_balance=(wallet.opening_balance or ZERO_MONEY)+old_amount-row.amount
            audit.amount=row.amount
            audit.original_date=row.date
        if row.kind == "expense" and row.status == "approved":
            problem = overdraft_error(row.wallet_id, row.amount, skip_tx_id=row.id)
            if problem:
                db.session.rollback()
                return err(problem)
        problem = apply_receipt(row, d)
        if problem:
            db.session.rollback()
            return err(problem)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            app.logger.exception("Transaction update failed")
            return err("Could not save these changes. Please refresh and try again.", 500)
        return jsonify(ok=1, status=row.status)
    match=re.match(r"^Source:\s*([^·]+?)(?:\s*·\s*(.*))?$",row.note or "")
    stored_source=match.group(1).strip() if match else ""
    stored_note=(match.group(2) or "").strip() if match else row.note
    return jsonify(id=row.id, kind=row.kind, amount=row.amount, category=row.category,
                   note=stored_note, source=stored_source, date=row.date.isoformat(), status=row.status, receipt_data=row.receipt_data,
                   wallet_id=row.wallet_id if row.user_id == g.u.id else None, mine=row.user_id == g.u.id)


@app.post("/api/transactions/<int:i>/<any(approve, reject):decision>")
@fam
def tx_decide(i, decision):
    if not can_manage_finances():
        return err("Only a Parent or the family owner can approve expenses", 403)
    row = Tx.query.filter_by(id=i, family_id=g.f.id, status="pending").first_or_404()
    if not g.u.is_owner and row.user_id == g.u.id:
        return err("You cannot approve your own expense", 403)
    if decision == "approve" and row.kind == "expense":
        problem = overdraft_error(row.wallet_id, row.amount, skip_tx_id=row.id)
        if problem:
            return err(problem, 409)
    row.status = "approved" if decision == "approve" else "rejected"
    db.session.commit()
    return jsonify(ok=1, status=row.status)


def summarize(rows):
    inc = sum(r.amount for r in rows if r.kind == "income")
    exp = sum(r.amount for r in rows if r.kind == "expense")
    cats = {}
    for r in rows:
        if r.kind == "expense":
            cats[r.category] = cats.get(r.category, 0) + r.amount
    return {"income": inc, "expense": exp, "balance": inc - exp,
            "cats": {k: round(v * 100 / exp) for k, v in cats.items()} if exp else {}}


def year_rows(y):
    return approved_tx().filter(Tx.date >= date(y, 1, 1), Tx.date <= date(y, 12, 31)).all()


def wallet_period_snapshot(user_id, start, end):
    """Reconcile private wallet balances to a half-open local-date reporting period."""
    wallets = Wallet.query.filter_by(user_id=user_id, archived=False).order_by(Wallet.id).all()
    ids = {w.id for w in wallets}
    if not ids:
        return {"beginning": ZERO_MONEY, "existing_added": ZERO_MONEY, "income": ZERO_MONEY,
                "expense": ZERO_MONEY, "transfer_net": ZERO_MONEY, "adjustments": ZERO_MONEY,
                "ending": ZERO_MONEY, "distribution": []}
    created_dates = {}
    for w in wallets:
        created = w.created_at or datetime.combine(start, datetime.min.time())
        if created.tzinfo is None:
            created = created.replace(tzinfo=timezone.utc)
        created_dates[w.id] = created.astimezone(APP_TIMEZONE).date()
    opening_before = sum((w.opening_balance or ZERO_MONEY for w in wallets if created_dates[w.id] < start), ZERO_MONEY)
    existing_added = sum((max(ZERO_MONEY, w.opening_balance or ZERO_MONEY)
                          for w in wallets if start <= created_dates[w.id] < end), ZERO_MONEY)
    txs = Tx.query.filter(Tx.user_id == user_id, Tx.status == "approved", Tx.wallet_id.in_(ids)).all()
    def tx_net(rows):
        return (sum((r.amount for r in rows if r.kind == "income"), ZERO_MONEY)
                - sum((r.amount for r in rows if r.kind == "expense"), ZERO_MONEY))
    before = [r for r in txs if r.date < start]
    period = [r for r in txs if start <= r.date < end]
    transfers = WalletTransfer.query.filter(db.or_(WalletTransfer.from_wallet_id.in_(ids),
                                                   WalletTransfer.to_wallet_id.in_(ids))).all()
    def transfer_net(rows):
        return sum(((t.amount if t.to_wallet_id in ids else ZERO_MONEY)
                    - (t.amount if t.from_wallet_id in ids else ZERO_MONEY) for t in rows), ZERO_MONEY)
    before_transfers = [t for t in transfers if t.date < start]
    period_transfers = [t for t in transfers if start <= t.date < end]
    adjustments = WalletAdjustment.query.filter_by(user_id=user_id).filter(WalletAdjustment.wallet_id.in_(ids)).all()
    before_adjustments = sum((a.amount for a in adjustments if a.date < start), ZERO_MONEY)
    period_adjustments = sum((a.amount for a in adjustments if start <= a.date < end), ZERO_MONEY)
    beginning = (opening_before + tx_net(before) + transfer_net(before_transfers) + before_adjustments).quantize(CENTAVO)
    income = sum((r.amount for r in period if r.kind == "income"), ZERO_MONEY)
    expense = sum((r.amount for r in period if r.kind == "expense"), ZERO_MONEY)
    transfer_delta = transfer_net(period_transfers)
    ending = (beginning + existing_added + income - expense + transfer_delta + period_adjustments).quantize(CENTAVO)
    sums = wallet_sums(user_id=user_id)
    distribution = [{"id": w.id, "name": w.name, "kind": w.kind,
                     "balance": wallet_json(w, sums, {})["balance"]} for w in wallets]
    return {"beginning": beginning, "existing_added": existing_added, "income": income,
            "expense": expense, "transfer_net": transfer_delta, "adjustments": period_adjustments,
            "ending": ending, "distribution": distribution}


@app.get("/api/dashboard")
@fam
def dash():
    t = app_today()
    try:
        preset=request.args.get("period") or ("month_year" if (request.args.get("month") or request.args.get("year")) else "month")
        if preset == "custom":
            period_start=date.fromisoformat(request.args.get("start", ""))
            period_end=date.fromisoformat(request.args.get("end", ""))+timedelta(days=1)
            if period_end <= period_start or (period_end-period_start).days > 3660: raise ValueError
            report_year,report_month=period_start.year,period_start.month
        elif preset in ("month", "last_month", "year", "last_year"):
            if preset == "month": report_year,report_month=t.year,t.month
            elif preset == "last_month":
                prior=date(t.year,t.month,1)-timedelta(days=1);report_year,report_month=prior.year,prior.month
            elif preset == "year": report_year,report_month=t.year,1
            else: report_year,report_month=t.year-1,1
            period_start=date(report_year,report_month,1)
            period_end=date(report_year+1,1,1) if preset in ("year","last_year") else date(report_year+(report_month==12),report_month%12+1,1)
        else:
            report_year=int(request.args.get("year",t.year));report_month=int(request.args.get("month",t.month))
            if report_year<2000 or report_year>t.year+1 or report_month<1 or report_month>12:raise ValueError
            period_start=date(report_year,report_month,1);period_end=date(report_year+(report_month==12),report_month%12+1,1)
    except (TypeError,ValueError):return err("Choose a valid month and year")
    rows = approved_tx().order_by(Tx.date.desc(), Tx.id.desc()).all()
    current = [r for r in rows if period_start<=r.date<period_end]
    totals = summarize(current)
    categories = {}
    for row in current:
        if row.kind == "expense":
            categories[row.category] = categories.get(row.category, 0) + row.amount
    months = []
    if preset in ("month","last_month","month_year"):
        period_days=(period_end-period_start).days
        for first_day in range(1,period_days+1,7):
            bucket_start=period_start+timedelta(days=first_day-1)
            bucket_end=min(period_start+timedelta(days=first_day+6),period_end)
            bucket_rows=[r for r in current if bucket_start<=r.date<bucket_end]
            summary=summarize(bucket_rows)
            last_day=(bucket_end-timedelta(days=1)).day
            months.append({"label":f"{first_day}–{last_day}","income":summary["income"],"expense":summary["expense"]})
    else:
        chart_start=period_start if preset=="custom" else date(report_year,1,1)
        last_report_day=period_end-timedelta(days=1)
        chart_end=(date(last_report_day.year+(last_report_day.month==12),last_report_day.month%12+1,1)
                   if preset=="custom" else date(report_year+1,1,1))
        month_cursor=date(chart_start.year,chart_start.month,1)
        month_end=date(chart_end.year,chart_end.month,1)
        month_dates=[]
        while month_cursor<month_end and len(month_dates)<120:
            month_dates.append(month_cursor)
            month_cursor=date(month_cursor.year+(month_cursor.month==12),month_cursor.month%12+1,1)
        for month_date in month_dates:
            year,month=month_date.year,month_date.month
            summary = summarize([r for r in rows if r.date.year == year and r.date.month == month
                                 and chart_start <= r.date < chart_end])
            months.append({"label": month_date.strftime("%b %y"),
                           "income": summary["income"], "expense": summary["expense"]})
    goals = Goal.query.filter_by(family_id=g.f.id).all()
    saved, target = sum(x.saved for x in goals), sum(x.target for x in goals)
    members = {u.id: u.name for u in User.query.filter_by(family_id=g.f.id)}
    wallet_data = wallet_overview()
    wallet_period=wallet_period_snapshot(user_id=g.u.id, start=period_start, end=period_end)
    wallet_names = {w["id"]: w["name"] for w in wallet_data["wallets"]}
    recent = [{"kind": r.kind, "amount": r.amount, "category": r.category, "note": r.note,
               "date": r.date.isoformat(), "member": members.get(r.responsible_id, "Shared household"),
               "wallet": wallet_names.get(r.wallet_id)}
              for r in [x for x in rows if period_start<=x.date<period_end][:6]]
    bills = [{"id": b.id, "name": b.name, "amount": b.amount, "due": b.due.isoformat(),
              "overdue": b.due < t,
              "due_status": "overdue" if b.due < t else "due_today" if b.due == t else "upcoming"}
             for b in Bill.query.filter_by(family_id=g.f.id, paid=False).order_by(Bill.due).limit(5)]
    budget_rows = Budget.query.filter_by(family_id=g.f.id).order_by(Budget.category).all()
    budget_progress = []
    for budget in budget_rows:
        spent = sum(r.amount for r in current if r.kind == "expense" and r.category == budget.category)
        ratio = round(spent * 100 / budget.monthly_limit) if budget.monthly_limit else 0
        budget_progress.append({"id": budget.id, "category": budget.category, "limit": budget.monthly_limit,
                               "spent": spent, "percent": ratio,
                               "status": "exceeded" if ratio >= 100 else "approaching" if ratio >= 80 else "normal"})
    approvals = [{"id": r.id, "kind": r.kind, "amount": r.amount, "category": r.category, "note": r.note,
                  "date": r.date.isoformat(), "member": members.get(r.responsible_id, "Shared household"),
                  "has_receipt": bool(r.receipt_data)}
                 for r in Tx.query.filter_by(family_id=g.f.id, status="pending").order_by(Tx.date.desc())] if can_manage_finances() else []
    totals.update(category_totals=categories, months=months, recent=recent, bills=bills,
                   budgets=budget_progress, approvals=approvals,
                   wallets=wallet_data["wallets"][:3], wallet_count=len(wallet_data["wallets"]),
                   wallet_totals=wallet_data["totals"],
                   wallet_balance=wallet_data["totals"]["available"]-wallet_data["totals"]["owed"],
                   wallet_period={"beginning_balance":wallet_period["beginning"],
                                  "existing_funds_added":wallet_period["existing_added"],
                                  "income":wallet_period["income"],"expense":wallet_period["expense"],
                                  "transfer_net":wallet_period["transfer_net"],"adjustments":wallet_period["adjustments"],
                                  "ending_balance":wallet_period["ending"]},
                   wallet_distribution=wallet_period["distribution"],
                   savings={"saved": saved, "target": target,
                            "percent": min(100, round(saved * 100 / target)) if target else 0})
    totals["selected"]={"year":report_year,"month":report_month}
    if preset!="month_year":
        totals["selected"].update(period=preset,start=period_start.isoformat(),
                                  end=(period_end-timedelta(days=1)).isoformat())
    return jsonify(totals)


@app.get("/api/reports")
@fam
def reports():
    today = app_today()
    try:
        report_year = int(request.args.get("year", today.year))
        report_month = int(request.args.get("month", today.month))
        if report_year < 2000 or report_year > today.year + 1 or report_month < 1 or report_month > 12:
            raise ValueError
    except (TypeError, ValueError):
        return err("Choose a valid month and year")
    t = date(report_year, report_month, min(today.day, 28))
    rows = approved_tx().filter(Tx.date >= date(report_year, 1, 1), Tx.date < date(report_year + 1, 1, 1)).all()
    goals = Goal.query.filter_by(family_id=g.f.id).all()
    tgt = sum(x.target for x in goals)
    months = {m: summarize([r for r in rows if r.date.month == m]) for m in range(1, 13)}
    selected_rows = [r for r in rows if r.date.month == report_month]
    month_rows = [r for r in selected_rows if r.kind == "expense"]
    category_totals = {}
    for row in month_rows:
        category_totals[row.category] = category_totals.get(row.category, 0) + row.amount
    advanced = None
    if premium():
        first = date(report_year, report_month, 1)
        prev_first = (first - timedelta(days=1)).replace(day=1)
        last_month, by_member = {}, {}
        for r in approved_tx().filter(Tx.kind == "expense", Tx.date >= prev_first, Tx.date < first):
            last_month[r.category] = last_month.get(r.category, 0) + r.amount
        members = {u.id: u.name for u in User.query.filter_by(family_id=g.f.id)}
        for r in month_rows:
            name = members.get(r.responsible_id, "Shared household")
            by_member[name] = by_member.get(name, 0) + r.amount
        days_in_month = ((first + timedelta(days=32)).replace(day=1) - first).days
        elapsed_days = today.day if (report_year,report_month)==(today.year,today.month) else days_in_month
        daily = sum(category_totals.values()) / max(1, elapsed_days)
        advanced = {"daily_average": daily, "projected": daily * days_in_month,
                    "last_month": last_month, "last_month_total": sum(last_month.values()),
                    "by_member": by_member}
    return jsonify(month=summarize(selected_rows),
                   year=summarize(rows), months=months,
                   category_totals=category_totals, advanced=advanced,
                   savings=round(sum(x.saved for x in goals) * 100 / tgt) if tgt else 0,
                   selected={"year":report_year,"month":report_month})


def csv_cell(v):
    """Stop spreadsheet apps from running a note like =HYPERLINK(...) as a formula."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@app.get("/api/export")
@fam
def export():
    if not premium():
        return err("Data export is a Premium feature", 403)
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["date", "type", "category", "amount", "note"])
    for r in approved_tx().order_by(Tx.date):
        w.writerow([r.date, r.kind, csv_cell(r.category), r.amount, csv_cell(r.note)])
    return Response(out.getvalue(), mimetype="text/csv")


@app.route("/api/bills", methods=["GET", "POST"])
@fam
def bills():
    if request.method == "POST":
        if not can_manage_finances():
            return err("Only a Parent or the family owner can manage bills", 403)
        d = body()
        try:
            amt = num(d.get("amount"))
            due = pdate(d.get("due"))
        except ValueError as e:
            return err(str(e))
        name = d.get("name") if isinstance(d.get("name"), str) else ""
        if not name.strip():
            return err("Bill name required")
        db.session.add(Bill(family_id=g.f.id, name=name.strip()[:120], amount=amt, due=due))
        db.session.commit()
        return jsonify(ok=1)
    rows = Bill.query.filter_by(family_id=g.f.id, paid=False).order_by(Bill.due)
    t = app_today()
    return jsonify([{"id": b.id, "name": b.name, "amount": b.amount, "due": b.due.isoformat(),
                     "due_status": "overdue" if b.due < t else "due_today" if b.due == t else "upcoming"}
                    for b in rows])


@app.route("/api/bills/<int:i>", methods=["GET", "PUT", "DELETE"])
@fam
def bill_detail(i):
    bill = Bill.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    if request.method != "GET" and not can_manage_finances():
        return err("Only a Parent or the family owner can manage bills", 403)
    if bill.paid:
        return err("Paid bills can no longer be changed", 409)
    if request.method == "DELETE":
        db.session.delete(bill)
        db.session.commit()
        return jsonify(ok=1)
    if request.method == "PUT":
        d = body()
        name = d.get("name") if isinstance(d.get("name"), str) else ""
        if not name.strip():
            return err("Bill name required")
        try:
            amount, due = num(d.get("amount")), pdate(d.get("due"))
        except ValueError as e:
            return err(str(e))
        bill.name, bill.amount, bill.due = name.strip()[:120], amount, due
        db.session.commit()
        return jsonify(ok=1)
    return jsonify(id=bill.id, name=bill.name, amount=bill.amount, due=bill.due.isoformat())


@app.post("/api/bills/<int:i>/pay")
@fam
def pay(i):
    if not can_manage_finances():
        return err("Only a Parent or the family owner can mark bills as paid", 403)
    b = Bill.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    if b.paid:
        return err("This bill has already been paid", 409)
    wallet_id, problem = wallet_from(body(), g.u.id)
    problem = problem or overdraft_error(wallet_id, b.amount)
    if problem:
        return err(problem)
    b.paid = True
    db.session.add(Tx(family_id=g.f.id, user_id=g.u.id, kind="expense", wallet_id=wallet_id,
                      amount=b.amount, category="Bills", note=b.name, date=app_today()))
    db.session.commit()
    return jsonify(ok=1)


@app.route("/api/goals", methods=["GET", "POST"])
@fam
def goals():
    if request.method == "POST":
        if not can_manage_finances():
            return err("Only a Parent or the family owner can create savings goals", 403)
        d = body()
        try:
            tgt = num(d.get("target"))
        except ValueError as e:
            return err(str(e))
        name = d.get("name") if isinstance(d.get("name"), str) else ""
        if not name.strip():
            return err("Goal name required")
        db.session.add(Goal(family_id=g.f.id, name=name.strip()[:120], target=tgt, saved=0))
        db.session.commit()
        return jsonify(ok=1)
    goals = Goal.query.filter_by(family_id=g.f.id).all()
    counts = {goal.id: GoalContribution.query.filter_by(goal_id=goal.id).count() for goal in goals}
    return jsonify([{"id": x.id, "name": x.name, "target": x.target, "saved": x.saved,
                     "remaining": max(0, round(x.target - x.saved, 2)),
                     "contributions": counts.get(x.id, 0)}
                    for x in goals])


@app.route("/api/goals/<int:i>", methods=["GET", "PUT", "DELETE"])
@fam
def goal_detail(i):
    goal = Goal.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    if request.method != "GET" and not can_manage_finances():
        return err("Only a Parent or the family owner can change savings goals", 403)
    if request.method == "DELETE":
        GoalContribution.query.filter_by(goal_id=goal.id, family_id=g.f.id).delete()
        db.session.delete(goal)
        db.session.commit()
        return jsonify(ok=1)
    if request.method == "PUT":
        d = body()
        name = d.get("name") if isinstance(d.get("name"), str) else ""
        if not name.strip():
            return err("Goal name required")
        try:
            target = num(d.get("target"))
        except ValueError as e:
            return err(str(e))
        if target < goal.saved:
            return err(f"The target can't be less than the ₱{goal.saved:,.2f} already saved")
        goal.name, goal.target = name.strip()[:120], target
        db.session.commit()
        return jsonify(ok=1)
    contributions = GoalContribution.query.filter_by(
        goal_id=goal.id, family_id=g.f.id
    ).order_by(GoalContribution.date.desc(), GoalContribution.id.desc()).limit(100).all()
    return jsonify(id=goal.id, name=goal.name, target=goal.target, saved=goal.saved,
                   remaining=max(0, round(goal.target - goal.saved, 2)),
                   contributions=[{"id": c.id, "amount": c.amount, "note": c.note,
                                   "date": c.date.isoformat(),
                                   "member": c.member_name or "Family member"}
                                  for c in contributions])


@app.post("/api/goals/<int:i>/add")
@fam
def goal_add(i):
    goal = Goal.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    d = body()
    try:
        amount = num(d.get("amount"))
    except ValueError as e:
        return err(str(e))
    remaining = max(0, round(goal.target - goal.saved, 2))
    if remaining <= 0:
        return err("This savings goal has already been reached", 409)
    if amount > remaining:
        return err(f"You can add up to ₱{remaining:,.2f} to this goal", 409)
    note = d.get("note") if isinstance(d.get("note"), str) else ""
    contribution = GoalContribution(family_id=g.f.id, goal_id=goal.id, user_id=g.u.id,
                                    member_name=g.u.name[:120], amount=amount, note=note[:200])
    goal.saved = round(goal.saved + amount, 2)
    db.session.add(contribution)
    db.session.commit()
    return jsonify(ok=1, saved=goal.saved, remaining=max(0, round(goal.target - goal.saved, 2)))


@app.route("/api/budgets", methods=["GET", "POST"])
@fam
def budgets():
    if request.method == "POST":
        if not can_manage_finances():
            return err("Only a Parent or the family owner can manage budgets", 403)
        d = body()
        category = d.get("category") if isinstance(d.get("category"), str) else ""
        if not category.strip() or len(category.strip()) > 60:
            return err("Enter a valid budget category")
        try:
            monthly_limit = num(d.get("monthly_limit"))
        except ValueError as e:
            return err(str(e))
        budget = Budget.query.filter_by(family_id=g.f.id, category=category.strip()).first()
        if budget:
            budget.monthly_limit = monthly_limit
        elif not premium() and Budget.query.filter_by(family_id=g.f.id).count() >= FREE_BUDGETS:
            return err(f"The Free plan includes {FREE_BUDGETS} budgets. Upgrade to Premium for unlimited budgets.", 403)
        else:
            budget = Budget(family_id=g.f.id, category=category.strip(), monthly_limit=monthly_limit)
            db.session.add(budget)
        db.session.commit()
        return jsonify(ok=1, id=budget.id)
    t = app_today()
    spent = {}
    for row in approved_tx().filter(Tx.kind == "expense", Tx.date >= t.replace(day=1), Tx.date <= t):
        spent[row.category] = spent.get(row.category, 0) + row.amount
    return jsonify([{"id": b.id, "category": b.category, "monthly_limit": b.monthly_limit,
                     "spent": spent.get(b.category, 0)}
                    for b in Budget.query.filter_by(family_id=g.f.id).order_by(Budget.category)])


@app.route("/api/budgets/<int:i>", methods=["PUT", "DELETE"])
@fam
def budget_detail(i):
    if not can_manage_finances():
        return err("Only a Parent or the family owner can manage budgets", 403)
    budget = Budget.query.filter_by(id=i, family_id=g.f.id).first_or_404()
    if request.method == "DELETE":
        db.session.delete(budget)
        db.session.commit()
        return jsonify(ok=1)
    d = body()
    category = d.get("category") if isinstance(d.get("category"), str) else ""
    if not category.strip() or len(category.strip()) > 60:
        return err("Enter a valid budget category")
    try:
        monthly_limit = num(d.get("monthly_limit"))
    except ValueError as e:
        return err(str(e))
    other = Budget.query.filter(Budget.family_id == g.f.id, Budget.category == category.strip(), Budget.id != i).first()
    if other:
        return err("A budget already exists for that category")
    budget.category, budget.monthly_limit = category.strip(), monthly_limit
    db.session.commit()
    return jsonify(ok=1)


# ---------- Bank wallets: Cash Wallet and Card Wallet (one set per user account) ----------

def wallet_sums(user_id=None, since=None, until=None):
    """Aggregate one user's wallet activity, optionally within the half-open [since, until) date range."""
    user_id = g.u.id if user_id is None else user_id
    q = db.session.query(Tx.wallet_id, Tx.kind, db.func.sum(Tx.amount)).filter(
        Tx.user_id == user_id, Tx.status == "approved", Tx.wallet_id.isnot(None))
    if since:
        q = q.filter(Tx.date >= since)
    if until:
        q = q.filter(Tx.date < until)
    out = {}
    for wid, kind, total in q.group_by(Tx.wallet_id, Tx.kind):
        out.setdefault(wid, {"income": ZERO_MONEY, "expense": ZERO_MONEY})[kind] = total or ZERO_MONEY
    owned_wallet_ids = [w.id for w in Wallet.query.filter_by(user_id=user_id).all()]
    transfers = WalletTransfer.query.filter(db.or_(WalletTransfer.from_wallet_id.in_(owned_wallet_ids),
                                                   WalletTransfer.to_wallet_id.in_(owned_wallet_ids))) if owned_wallet_ids else []
    for t in transfers:
        if since and t.date < since:
            continue
        if until and t.date >= until:
            continue
        if t.from_wallet_id in owned_wallet_ids:
            out.setdefault(t.from_wallet_id, {"income": ZERO_MONEY, "expense": ZERO_MONEY})["transfer_out"] = out.setdefault(t.from_wallet_id, {}).get("transfer_out", ZERO_MONEY) + t.amount
        if t.to_wallet_id in owned_wallet_ids:
            out.setdefault(t.to_wallet_id, {"income": ZERO_MONEY, "expense": ZERO_MONEY})["transfer_in"] = out.setdefault(t.to_wallet_id, {}).get("transfer_in", ZERO_MONEY) + t.amount
    for a in WalletAdjustment.query.filter_by(user_id=user_id):
        if since and a.date < since:
            continue
        if until and a.date >= until:
            continue
        out.setdefault(a.wallet_id, {"income": ZERO_MONEY, "expense": ZERO_MONEY})["adjustment"] = out.setdefault(a.wallet_id, {}).get("adjustment", ZERO_MONEY) + a.amount
    return out


def is_credit(w):
    return w.kind == "card" and w.card_type == "credit"


def wallet_json(w, sums, month_sums):
    s, m = sums.get(w.id, {}), month_sums.get(w.id, {})
    income, expense = s.get("income", ZERO_MONEY), s.get("expense", ZERO_MONEY)
    balance = ((w.opening_balance or ZERO_MONEY) + income - expense + s.get("transfer_in", ZERO_MONEY)
                    - s.get("transfer_out", ZERO_MONEY) + s.get("adjustment", ZERO_MONEY)).quantize(CENTAVO)
    out = {"id": w.id, "kind": w.kind, "name": w.name, "bank": w.bank, "opening_balance": w.opening_balance,
           "description": w.description, "archived": bool(w.archived), "card_type": w.card_type,
           "last4": w.last4, "credit_limit": w.credit_limit, "balance": balance,
           "income": income, "expense": expense,
           "month_income": m.get("income", ZERO_MONEY), "month_expense": m.get("expense", ZERO_MONEY)}
    if is_credit(w):
        out["owed"] = max(ZERO_MONEY, -balance).quantize(CENTAVO)
        out["available"] = max(ZERO_MONEY, w.credit_limit + balance).quantize(CENTAVO) if w.credit_limit else None
    return out


def wallet_overview():
    """The signed-in account's wallets (cash first) with live balances, plus totals."""
    today = app_today()
    month_start = today.replace(day=1)
    month_end = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    sums = wallet_sums(user_id=g.u.id)
    month_sums = wallet_sums(user_id=g.u.id, since=month_start, until=month_end)
    rows = sorted(Wallet.query.filter_by(user_id=g.u.id, archived=False).all(), key=lambda w: (w.kind != "cash", w.id))
    wallets = [wallet_json(w, sums, month_sums) for w in rows]
    cash = sum(w["balance"] for w in wallets if w["kind"] == "cash")
    bank = sum(w["balance"] for w in wallets if w["kind"] == "bank")
    ewallet = sum(w["balance"] for w in wallets if w["kind"] == "ewallet")
    debit = sum(w["balance"] for w in wallets if w["kind"] == "card" and w["card_type"] != "credit")
    owed = sum(w["owed"] for w in wallets if w["card_type"] == "credit" and w["kind"] == "card")
    return {"wallets": wallets, "totals": {"cash": round(cash, 2), "bank": round(bank, 2),
                                           "ewallet": round(ewallet, 2), "debit": round(debit, 2),
                                           "available": round(cash + bank + ewallet + debit, 2), "owed": round(owed, 2)}}


def parse_wallet(d, kind, with_balance=True):
    """Validated wallet fields from a request body. Raises ValueError with a user-facing message."""
    name = d.get("name") if isinstance(d.get("name"), str) else ""
    name = name.strip()
    if not name:
        raise ValueError("Wallet name required")
    if len(name) > 80:
        raise ValueError("Wallet name must be 80 characters or fewer")
    out = {"name": name}
    description = d.get("description") if isinstance(d.get("description"), str) else ""
    out["description"] = description.strip()[:200] or None
    raw = d.get("opening_balance")
    amount = ZERO_MONEY if raw in (None, "") else num0(raw)
    if kind in ("cash", "bank", "ewallet"):
        out.update(bank=None, card_type=None, last4=None, credit_limit=None)
        if kind in ("bank", "ewallet"):
            provider = d.get("bank") if isinstance(d.get("bank"), str) else ""
            out["bank"] = provider.strip()[:80] or None
        if with_balance:
            out["opening_balance"] = amount
        return out
    bank = d.get("bank") if isinstance(d.get("bank"), str) else ""
    out["bank"] = bank.strip()[:80] or None
    card_type = d.get("card_type")
    if card_type not in ("debit", "credit"):
        raise ValueError("Choose debit or credit")
    last4 = str(d.get("last4") if d.get("last4") is not None else "").strip()
    if not re.fullmatch(r"\d{4}", last4):
        raise ValueError("Enter only the last 4 digits of the card")
    out.update(card_type=card_type, last4=last4)
    limit = d.get("credit_limit")
    out["credit_limit"] = num(limit) if card_type == "credit" and limit not in (None, "") else None
    if with_balance:
        out["opening_balance"] = -amount if card_type == "credit" else amount  # credit: stored as money owed
    return out


def own_wallet(i):
    return Wallet.query.filter_by(id=i, user_id=g.u.id).first_or_404()


@app.route("/api/wallets", methods=["GET", "POST"])
@fam
def wallets():
    if request.method == "POST":
        d = body()
        kind = d.get("kind")
        if kind not in ("cash", "card", "bank", "ewallet"):
            return err("Choose cash, bank account, e-wallet, or card")
        if Wallet.query.filter_by(user_id=g.u.id, archived=False).count() >= MAX_WALLETS:
            return err(f"An account can have up to {MAX_WALLETS} wallets")
        try:
            fields = parse_wallet(d, kind)
        except ValueError as e:
            return err(str(e))
        is_credit_card = kind == "card" and fields.get("card_type") == "credit"
        funding = d.get("funding_source", "existing") if not is_credit_card else "existing"
        if funding not in ("existing", "income", "transfer"):
            return err("Choose existing funds, new income, or a wallet transfer")
        amount = fields.pop("opening_balance", ZERO_MONEY)
        if funding != "existing" and amount <= ZERO_MONEY:
            return err("Enter the amount to add to this wallet")
        wallet = Wallet(user_id=g.u.id, kind=kind, **fields,
                        opening_balance=(amount if funding == "existing" else ZERO_MONEY))
        try:
            with db.session.begin_nested():
                db.session.add(wallet)
                db.session.flush()
                if funding == "income":
                    try:
                        if not d.get("income_date"): raise ValueError("Enter the date this income was received")
                        income_date = pdate(d.get("income_date"))
                        responsible_id = int(d.get("responsible_id", g.u.id))
                    except (ValueError, TypeError) as e:
                        raise ValueError(str(e) or "Choose a family member")
                    category = d.get("income_category", "Other")
                    source = d.get("income_source", "")
                    note = d.get("income_note", "")
                    if category not in ("Salary", "Allowance", "Business", "Gift", "Other"):
                        raise ValueError("Choose a valid income category")
                    if not isinstance(source,str) or not source.strip() or len(source)>100:
                        raise ValueError("Enter an income source up to 100 characters")
                    if responsible_id != g.u.id and not can_manage_finances():
                        raise ValueError("Only a Parent or family owner can record income for another member")
                    if not User.query.filter_by(id=responsible_id, family_id=g.f.id).first():
                        raise ValueError("Choose a current family member")
                    details = " · ".join(x for x in ((f"Source: {source.strip()}" if isinstance(source,str) and source.strip() else ""),
                                                        (note.strip() if isinstance(note,str) else "")) if x)[:200]
                    db.session.add(Tx(family_id=g.f.id, user_id=g.u.id, responsible_id=responsible_id,
                                      kind="income", amount=amount, category=category,
                                      note=details, date=income_date, status="approved", wallet_id=wallet.id))
                elif funding == "transfer":
                    try:
                        source_id = int(d.get("from_wallet_id"))
                        transfer_date = pdate(d.get("transfer_date"))
                    except (ValueError, TypeError) as e:
                        raise ValueError(str(e) or "Choose a source wallet")
                    source_wallet = Wallet.query.filter_by(id=source_id, user_id=g.u.id, archived=False).first()
                    if not source_wallet or source_wallet.id == wallet.id:
                        raise ValueError("Choose one of your other active wallets")
                    problem = overdraft_error(source_wallet.id, amount)
                    if problem:
                        raise ValueError(problem)
                    db.session.add(WalletTransfer(family_id=g.f.id, user_id=g.u.id,
                                      from_wallet_id=source_wallet.id, to_wallet_id=wallet.id,
                                      amount=amount, fee=ZERO_MONEY, date=transfer_date,
                                      note="Opening transfer"))
            db.session.commit()
        except ValueError as e:
            db.session.rollback()
            return err(str(e))
        except Exception:
            db.session.rollback()
            app.logger.exception("Wallet creation failed")
            return err("Could not create the wallet. No funds were moved.", 500)
        return jsonify(ok=1, id=wallet.id)
    return jsonify(wallet_overview())


@app.route("/api/wallets/<int:i>", methods=["GET", "PUT", "DELETE"])
@fam
def wallet_detail(i):
    wallet = own_wallet(i)
    if request.method == "DELETE":
        # Keep the wallet and its transaction links for historical records.
        wallet.archived = True
        db.session.commit()
        return jsonify(ok=1)
    if request.method == "PUT":
        try:
            fields = parse_wallet({**body(), "card_type": wallet.card_type}, wallet.kind, with_balance=False)
        except ValueError as e:
            return err(str(e))
        for key, value in fields.items():
            setattr(wallet, key, value)
        db.session.commit()
        return jsonify(ok=1)
    today = app_today()
    month_start = today.replace(day=1)
    month_end = date(today.year + (today.month == 12), today.month % 12 + 1, 1)
    out = wallet_json(wallet, wallet_sums(user_id=g.u.id),
                      wallet_sums(user_id=g.u.id, since=month_start, until=month_end))
    members = {u.id: u.name for u in User.query.filter_by(family_id=g.f.id)}
    rows = Tx.query.filter_by(user_id=g.u.id, wallet_id=wallet.id).order_by(Tx.date.desc(), Tx.id.desc()).limit(30)
    out["transactions"] = [tx_row(r, members, {wallet.id: wallet.name}) for r in rows]
    out["reclassifications"] = [{"id": a.id,"amount":a.amount,"date":a.original_date.isoformat(),
                                 "reason":a.reason,"status":a.status}
                                for a in WalletReclassification.query.filter_by(wallet_id=wallet.id,user_id=g.u.id).order_by(WalletReclassification.created_at.desc()).limit(30)]
    return jsonify(out)


@app.post("/api/wallets/<int:i>/reclassify-opening")
@fam
def wallet_reclassify_opening(i):
    wallet=own_wallet(i);d=body()
    if is_credit(wallet):return err("Credit card balances cannot be reclassified as income")
    try:
        amount=num(d.get("amount"));income_date=pdate(d.get("date"));responsible_id=int(d.get("responsible_id",g.u.id))
    except (ValueError,TypeError) as e:return err(str(e) or "Enter valid income details")
    if amount>(wallet.opening_balance or ZERO_MONEY):return err("That amount is larger than the remaining opening balance")
    category=d.get("category","Other");source=d.get("source","");note=d.get("note","")
    if category not in ("Salary","Allowance","Business","Gift","Other"):return err("Choose a valid income category")
    if not isinstance(source,str) or not source.strip() or len(source)>100:return err("Enter the income source")
    if responsible_id!=g.u.id and not can_manage_finances():return err("Only a Parent or family owner can record income for another member",403)
    if not User.query.filter_by(id=responsible_id,family_id=g.f.id).first():return err("Choose a current family member")
    note=" · ".join(x for x in (f"Source: {source.strip()}",(note.strip() if isinstance(note,str) else "")) if x)[:200]
    try:
        with db.session.begin_nested():
            wallet.opening_balance=(wallet.opening_balance-amount).quantize(CENTAVO)
            row=Tx(family_id=g.f.id,user_id=g.u.id,responsible_id=responsible_id,kind="income",amount=amount,
                   category=category,note=note,date=income_date,status="approved",wallet_id=wallet.id)
            db.session.add(row);db.session.flush()
            db.session.add(WalletReclassification(family_id=g.f.id,user_id=g.u.id,wallet_id=wallet.id,
                transaction_id=row.id,amount=amount,original_date=income_date,reason=note))
        db.session.commit()
    except Exception:
        db.session.rollback();app.logger.exception("Opening balance reclassification failed")
        return err("Could not reclassify these funds. The wallet balance was not changed.",500)
    return jsonify(ok=1,transaction_id=row.id)


@app.post("/api/wallets/<int:i>/adjust")
@fam
def wallet_adjust(i):
    """Correct a wallet to match reality: cash/debit balance, or the amount currently owed on a credit card."""
    wallet = own_wallet(i)
    d = body()
    try:
        target = num0(d.get("amount"))
    except ValueError as e:
        return err(str(e))
    reason = d.get("reason") if isinstance(d.get("reason"), str) else ""
    if not reason.strip():
        return err("Enter a reason for this adjustment")
    current = wallet_json(wallet, wallet_sums(user_id=g.u.id), {})["balance"]
    desired = -target if is_credit(wallet) else target
    adjustment_date = pdate(d.get("date"))
    db.session.add(WalletAdjustment(family_id=g.f.id, user_id=g.u.id, wallet_id=wallet.id,
                                    amount=(desired-current).quantize(CENTAVO), reason=reason.strip()[:200], date=adjustment_date))
    db.session.commit()
    return jsonify(ok=1)


@app.get("/api/wallets/<int:i>/adjustments")
@fam
def wallet_adjustments(i):
    own_wallet(i)
    rows = WalletAdjustment.query.filter_by(wallet_id=i, user_id=g.u.id).order_by(
        WalletAdjustment.date.desc(), WalletAdjustment.id.desc()).limit(100)
    return jsonify([{"id": a.id, "amount": a.amount, "reason": a.reason,
                     "date": a.date.isoformat(), "member": g.u.name} for a in rows])


@app.route("/api/wallet-transfers", methods=["GET", "POST"])
@fam
def wallet_transfers():
    if request.method == "GET":
        ids = [w.id for w in Wallet.query.filter_by(user_id=g.u.id).all()]
        rows = WalletTransfer.query.filter(db.or_(WalletTransfer.user_id == g.u.id,
                                                  WalletTransfer.from_wallet_id.in_(ids),
                                                  WalletTransfer.to_wallet_id.in_(ids))).order_by(WalletTransfer.date.desc(), WalletTransfer.id.desc()).limit(100) if ids else WalletTransfer.query.filter_by(user_id=g.u.id).order_by(WalletTransfer.date.desc(), WalletTransfer.id.desc()).limit(100)
        names = {w.id: w.name for w in Wallet.query.filter_by(user_id=g.u.id).all()}
        return jsonify([{"id": t.id, "from_wallet_id": t.from_wallet_id, "to_wallet_id": t.to_wallet_id,
                         "from_wallet": names.get(t.from_wallet_id, "Family wallet"), "to_wallet": names.get(t.to_wallet_id, "Family wallet"),
                         "amount": t.amount, "fee": t.fee, "date": t.date.isoformat(), "note": t.note}
                        for t in rows])
    d = body()
    key = d.get("request_key") if isinstance(d.get("request_key"), str) else secrets.token_urlsafe(24)
    prior = WalletTransfer.query.filter_by(request_key=key).first()
    if prior:
        if prior.user_id != g.u.id:
            return err("Transfer request key is already used", 409)
        return jsonify(ok=1, id=prior.id, duplicate=1)
    try:
        source_id, target_id = int(d.get("from_wallet_id")), int(d.get("to_wallet_id"))
        amount, fee, transfer_date = num(d.get("amount")), num0(d.get("fee", 0)), pdate(d.get("date"))
    except (ValueError, TypeError) as e:
        return err(str(e) or "Choose valid wallets and amounts")
    if source_id == target_id:
        return err("Choose two different wallets")
    source, target = Wallet.query.filter_by(id=source_id, user_id=g.u.id, archived=False).first(), Wallet.query.filter_by(id=target_id, user_id=g.u.id, archived=False).first()
    if not source or not target:
        return err("Choose two of your active wallets")
    problem = overdraft_error(source.id, amount + fee)
    if problem:
        return err(problem)
    note = d.get("note") if isinstance(d.get("note"), str) else ""
    try:
        with db.session.begin_nested():
            row = WalletTransfer(family_id=g.f.id, user_id=g.u.id, from_wallet_id=source.id,
                                 to_wallet_id=target.id, amount=amount, fee=fee, date=transfer_date,
                                 note=note[:200], request_key=key[:80])
            db.session.add(row)
            if fee:
                db.session.add(Tx(family_id=g.f.id, user_id=g.u.id, wallet_id=source.id, kind="expense",
                                  amount=fee, category="Bank fees", note="Transfer fee", date=transfer_date))
        db.session.commit()
    except Exception:
        db.session.rollback()
        app.logger.exception("Wallet transfer failed")
        return err("Could not complete the transfer. No wallet balance was changed.", 500)
    return jsonify(ok=1, id=row.id)


if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")
