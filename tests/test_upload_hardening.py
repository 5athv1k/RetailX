"""Adversarial coverage for POST /dataset/upload.

Every failure here used to collapse into one message:

    400 Dataset processing error: list index out of range

with no traceback anywhere in the logs, so a real bug in the backtest ran for
several rounds looking like malformed input. The endpoint now bounds how many
bytes it will hold, allowlists extensions, keeps our own validation messages
as 400s, and reports anything unexpected as a 500 with the traceback logged.

All of these are rejections, so the scratch database is left untouched — the
happy path is asserted by test_phase4_security_spec.py, which switches the
dataset back to the benchmark when it is done.
"""

import io
import os

import pytest
import requests

BASE_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

LOGIN = {"email": "manager@retail.ai", "password": "manager123"}


@pytest.fixture(scope="module")
def manager_headers():
    res = requests.post(f"{BASE_URL}/auth/login", json=LOGIN)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _upload(headers, filename, payload, content_type="text/csv"):
    return requests.post(
        f"{BASE_URL}/dataset/upload",
        headers=headers,
        files={"file": (filename, io.BytesIO(payload), content_type)},
        timeout=120,
    )


def test_upload_requires_authentication():
    """No token: 401 before a single byte of the body is parsed."""
    res = _upload({}, "sales.csv", b"date,sku,store_id,units_sold,price\n")
    assert res.status_code == 401, res.text


def test_upload_rejects_body_over_the_size_limit(manager_headers):
    """Streamed body, so this never allocates 51 MB on the client either.

    Reading MAX+1 bytes is what bounds the server: UploadFile.read() with no
    argument buffers an arbitrarily large upload in RAM before returning.
    """
    boundary = "----retailxuploadfuzz"
    head = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="huge.csv"\r\n'
        "Content-Type: text/csv\r\n\r\n"
    ).encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    chunk = b"a" * (1024 * 1024)

    def body():
        yield head
        for _ in range(51):
            yield chunk
        yield tail

    res = requests.post(
        f"{BASE_URL}/dataset/upload",
        headers={
            **manager_headers,
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        data=body(),
        timeout=300,
    )
    assert res.status_code == 413, f"expected 413, got {res.status_code}: {res.text[:300]}"
    assert "upload limit" in res.json()["detail"]


@pytest.mark.parametrize(
    "filename,payload,content_type",
    [
        # Zero bytes: caught before pandas ever opens it.
        ("empty.csv", b"", "text/csv"),
        # Extension outside the allowlist.
        ("notes.txt", b"date,sku\n2021-01-01,A\n", "text/plain"),
        ("image.png", b"\x89PNG\r\n\x1a\n", "image/png"),
        ("dataset.zip", b"PK\x03\x04", "application/zip"),
        # Allowed extension, hostile contents.
        ("binary.csv", b"\xff\xfe\x00\x01\x02\x80\x81", "application/octet-stream"),
        ("headers_only.csv", b"date,sku,store_id,units_sold,price\n", "text/csv"),
        ("wrong_columns.csv", b"when,thing,count\n2021-01-01,A,3\n", "text/csv"),
        # Excel extension, HTML body: pandas must not 500 on this.
        ("workbook.xlsx", b"<html><body>not a workbook</body></html>", "text/html"),
    ],
)
def test_malformed_uploads_return_400_not_500(manager_headers, filename, payload, content_type):
    res = _upload(manager_headers, filename, payload, content_type)
    assert res.status_code == 400, f"{filename}: expected 400, got {res.status_code}: {res.text[:300]}"
    detail = res.json()["detail"]
    assert detail, "error detail must explain what was wrong"
    # The old catch-all leaked raw exception text straight to the uploader.
    assert "list index out of range" not in detail
    assert "Traceback" not in detail


def test_missing_column_names_the_column_and_what_was_seen(manager_headers):
    res = _upload(
        manager_headers,
        "wrong_columns.csv",
        b"when,thing,count\n2021-01-01,A,3\n",
    )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "Required column" in detail, detail
    # An actionable message has to say what the file actually contained.
    assert "when" in detail and "Detected columns" in detail, detail


def test_unknown_extension_lists_the_accepted_ones(manager_headers):
    res = _upload(manager_headers, "dataset.7z", b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed")
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert ".csv" in detail and ".xlsx" in detail, detail
