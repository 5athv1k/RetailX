import os
import sqlite3
from pathlib import Path

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///../data/retail_demo.db")


def _path():
    raw = DATABASE_URL[len("sqlite:///"):]
    p = Path(raw)
    if not p.is_absolute():
        p = (Path(__file__).resolve().parents[1] / p).resolve()
    p.parent.mkdir(parents=True, exist_ok=True)
    return str(p)


def connect():
    if DATABASE_URL.startswith("sqlite:///"):
        c = sqlite3.connect(_path(), check_same_thread=False)
        c.row_factory = sqlite3.Row
        return c
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def placeholder(sql):
    return sql if DATABASE_URL.startswith("sqlite:///") else sql.replace("?", "%s")


def query(sql, params=()):
    c = connect()
    try:
        cur = c.cursor()
        cur.execute(placeholder(sql), params)
        return [row_dict(r) for r in cur.fetchall()]
    finally:
        c.close()


def row_dict(row):
    if isinstance(row, dict):
        return row
    if hasattr(row, "keys"):
        return {key: row[key] for key in row.keys()}
    return row
