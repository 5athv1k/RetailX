"""Provision an analyst or manager without putting a password on the command line."""

import argparse
import getpass
import re
import sqlite3
import sys

from .db import _hash_password, connect, execute, init_db, placeholder
from .settings import DEMO_EMAILS, PRODUCTION


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("email")
    parser.add_argument("--name", required=True)
    parser.add_argument("--role", required=True, choices=("analyst", "manager"))
    args = parser.parse_args()
    email = args.email.strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) or (PRODUCTION and email in DEMO_EMAILS):
        parser.error("Enter a valid non-demo email address.")

    password = getpass.getpass("Account password: ") if sys.stdin.isatty() else sys.stdin.readline().rstrip("\r\n")
    if len(password) < 14:
        parser.error("The account password must have at least 14 characters.")
    if sys.stdin.isatty() and password != getpass.getpass("Confirm account password: "):
        parser.error("The passwords do not match.")

    init_db()
    conn = connect()
    try:
        if not isinstance(conn, sqlite3.Connection):
            execute("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE", conn=conn)
        rows = execute(
            placeholder("""
            INSERT INTO users(id, email, password_hash, role, name)
            VALUES((SELECT COALESCE(MAX(id), 0) + 1 FROM users), ?, ?, ?, ?)
            ON CONFLICT(email) DO NOTHING RETURNING id
            """),
            (email, _hash_password(password), args.role, args.name), True, conn=conn,
        )
        if not rows:
            parser.error("An account with that email already exists.")
        conn.commit()
    finally:
        conn.close()
    print(f"Created {args.role} account for {email}.")


if __name__ == "__main__":
    main()
