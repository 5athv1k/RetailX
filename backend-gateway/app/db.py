import hashlib
import os
import secrets
import sqlite3
from pathlib import Path

from .settings import PRODUCTION

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///../data/retail_demo.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    email TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('analyst','manager')),
    name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dim_product (
    sku TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    cluster INTEGER NOT NULL,
    base_cost DOUBLE PRECISION NOT NULL,
    list_price DOUBLE PRECISION NOT NULL
);
CREATE TABLE IF NOT EXISTS dim_store (
    store_id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    region TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS dim_date (
    date_value DATE PRIMARY KEY,
    day_of_week INTEGER NOT NULL,
    day_name TEXT NOT NULL,
    month INTEGER NOT NULL,
    year INTEGER NOT NULL,
    is_holiday INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS dim_promo (
    promo_id INTEGER PRIMARY KEY,
    promo_flag INTEGER UNIQUE NOT NULL,
    promo_name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fact_sales (
    id INTEGER PRIMARY KEY,
    sale_date DATE NOT NULL,
    store_id INTEGER NOT NULL,
    sku TEXT NOT NULL,
    units_sold DOUBLE PRECISION NOT NULL,
    price DOUBLE PRECISION NOT NULL,
    cost DOUBLE PRECISION NOT NULL,
    promo INTEGER NOT NULL,
    holiday INTEGER NOT NULL,
    temp DOUBLE PRECISION NOT NULL,
    precipitation DOUBLE PRECISION NOT NULL,
    competitor_price DOUBLE PRECISION NOT NULL,
    inventory DOUBLE PRECISION NOT NULL,
    basket_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_sales_sku_store_date ON fact_sales(sku, store_id, sale_date);
CREATE TABLE IF NOT EXISTS price_recommendations (
    id INTEGER PRIMARY KEY,
    sku TEXT NOT NULL,
    store_id INTEGER NOT NULL,
    objective TEXT NOT NULL,
    current_price DOUBLE PRECISION NOT NULL,
    recommended_price DOUBLE PRECISION NOT NULL,
    expected_demand DOUBLE PRECISION NOT NULL,
    expected_revenue DOUBLE PRECISION NOT NULL,
    expected_margin DOUBLE PRECISION NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','overridden')),
    created_by TEXT NOT NULL,
    decided_by TEXT,
    override_price DOUBLE PRECISION,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    decided_at TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_recommendations_status_created ON price_recommendations(status, created_at DESC);
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS price_decisions (
    id SERIAL PRIMARY KEY,
    rec_id INT NOT NULL,
    decision VARCHAR(20),
    decided_by VARCHAR(100),
    decided_at TIMESTAMP,
    override_price NUMERIC
);
"""


def _hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
    return f"pbkdf2_sha256${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = stored.split("$", 2)
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 120_000).hex()
        return secrets.compare_digest(test, digest)
    except (ValueError, AttributeError):
        return False


def _sqlite_path() -> str:
    raw = DATABASE_URL[len("sqlite:///"):] if DATABASE_URL.startswith("sqlite:///") else "../data/retail_demo.db"
    p = Path(raw)
    if not p.is_absolute():
        # Resolve paths relative to the service root so sqlite:///../data/...
        # points to the repository data directory in both local and test runs.
        p = (Path(__file__).resolve().parents[1] / p).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def connect():
    if DATABASE_URL.startswith("sqlite:///"):
        conn = sqlite3.connect(_sqlite_path(), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def execute(sql: str, params=(), fetch: bool = False, many: bool = False, conn=None):
    """Run a statement.

    When ``conn`` is None (default) this opens, commits and closes its own
    connection — the historical behaviour. When a caller passes ``conn`` the
    caller owns the transaction: the statement runs on that connection and is
    NOT committed or closed here, so callers can group multiple statements
    into one commit/rollback boundary (see the upload ingest).
    """
    own = conn is None
    if own:
        conn = connect()
    try:
        cur = conn.cursor()
        if many:
            cur.executemany(sql, params)
        else:
            cur.execute(sql, params)
        rows = cur.fetchall() if fetch else None
        if own:
            conn.commit()
        return rows
    finally:
        if own:
            conn.close()


def placeholder(sql: str) -> str:
    return sql if DATABASE_URL.startswith("sqlite:///") else sql.replace("?", "%s")


def row_dict(row):
    """Normalize sqlite3.Row / psycopg dict_row / tuple-like rows to a mapping."""
    if row is None:
        return None
    if isinstance(row, dict):
        return row
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    return row


def scalar(rows, key: str | None = None, default=0):
    """Read the first scalar value from either dict-style or tuple-style rows."""
    if not rows:
        return default
    row = rows[0]
    if key is not None:
        mapped = row_dict(row)
        if isinstance(mapped, dict):
            return mapped.get(key, default)
    if isinstance(row, dict):
        return next(iter(row.values()), default)
    if hasattr(row, "keys"):
        mapped = row_dict(row)
        return next(iter(mapped.values()), default)
    return row[0]


def init_db():
    conn = connect()
    try:
        cur = conn.cursor()
        if DATABASE_URL.startswith("sqlite:///"):
            cur.executescript(SCHEMA)
        else:
            for statement in [x.strip() for x in SCHEMA.split(";") if x.strip()]:
                cur.execute(statement)
        conn.commit()

        # CREATE TABLE IF NOT EXISTS cannot add a column to a table that already
        # exists, so datasets created before Upload Studio accepted a basket /
        # transaction identifier need an explicit migration. Run it on its own
        # connection: on Postgres a rejected ALTER aborts the transaction, which
        # would otherwise poison every statement below.
        try:
            execute("ALTER TABLE fact_sales ADD COLUMN basket_id TEXT")
        except Exception:
            pass

        if DATABASE_URL.startswith("sqlite:///"):
            columns = {row[1] for row in cur.execute("PRAGMA table_info(price_recommendations)")}
            if "scenario_snapshot" not in columns:
                cur.execute("ALTER TABLE price_recommendations ADD COLUMN scenario_snapshot TEXT")
        else:
            cur.execute("ALTER TABLE price_recommendations ADD COLUMN IF NOT EXISTS scenario_snapshot TEXT")

        cur.execute("SELECT COUNT(*) AS user_count FROM users")
        if int(scalar(cur.fetchall(), "user_count")) == 0 and not PRODUCTION:
            users = [
                (1, "analyst@retail.ai", _hash_password("analyst123"), "analyst", "Black"),
                (2, "manager@retail.ai", _hash_password("manager123"), "manager", "Sathvik"),
            ]
            stmt = placeholder("INSERT INTO users(id,email,password_hash,role,name) VALUES(?,?,?,?,?)")
            cur.executemany(stmt, users)

        cur.execute("SELECT COUNT(*) AS product_count FROM dim_product")
        if int(scalar(cur.fetchall(), "product_count")) == 0 and not PRODUCTION:
            from .seed import seed_demo
            seed_demo(conn)
        conn.commit()
    finally:
        conn.close()
