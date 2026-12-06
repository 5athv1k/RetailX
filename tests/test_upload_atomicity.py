"""Atomicity mechanics behind the upload transaction (H6).

process_company_dataset_upload groups every DELETE/INSERT onto one connection
via execute(..., conn=ingest) and commits once at the end; any exception rolls
the whole swap back. These tests pin the db.execute() contract that makes that
possible, against the scratch Postgres (retail_test) that pytest already
spins up — rollbacks must hold at the database layer, not just the happy path.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend-gateway"))

from app.db import execute  # noqa: E402  — function under test

import psycopg  # noqa: E402

PG = os.getenv("TEST_DATABASE_URL", "postgresql://retail:retail@localhost:5432/retail_test")


def test_shared_conn_defers_commit_and_rolls_back():
    """A statement run with conn=... must NOT commit; caller rolls back."""
    conn = psycopg.connect(PG)
    try:
        execute(
            "INSERT INTO dim_store(store_id, name, city, region) "
            "VALUES (90001, 'Txn Probe', 'X', 'Y')",
            (),
            conn=conn,
        )
        # No caller commit yet → invisible to a second connection.
        outside = psycopg.connect(PG, autocommit=True)
        try:
            seen = outside.execute(
                "SELECT COUNT(*) FROM dim_store WHERE store_id = 90001"
            ).fetchone()[0]
        finally:
            outside.close()
        assert seen == 0, "execute(conn=...) committed without the caller"

        conn.rollback()
    finally:
        conn.close()

    check = psycopg.connect(PG, autocommit=True)
    try:
        assert check.execute(
            "SELECT COUNT(*) FROM dim_store WHERE store_id = 90001"
        ).fetchone()[0] == 0, "rolled-back row leaked into dim_store"
    finally:
        check.close()


def test_shared_conn_commit_is_explicit_and_visible():
    """The caller's commit — and only that — makes the batch visible."""
    conn = psycopg.connect(PG)
    try:
        execute(
            "INSERT INTO dim_store(store_id, name, city, region) "
            "VALUES (90002, 'Txn Probe 2', 'X', 'Y')",
            (),
            conn=conn,
        )
        conn.commit()
    finally:
        conn.close()

    check = psycopg.connect(PG, autocommit=True)
    try:
        assert check.execute(
            "SELECT COUNT(*) FROM dim_store WHERE store_id = 90002"
        ).fetchone()[0] == 1, "committed batch did not become visible"
        check.execute("DELETE FROM dim_store WHERE store_id = 90002")
    finally:
        check.close()
