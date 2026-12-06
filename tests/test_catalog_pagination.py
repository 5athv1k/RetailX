"""Catalog pagination and store discovery.

`GET /products` used to append `LIMIT 250` and return a bare array: a catalog
wider than the cap was cut off with no indication anything was missing, and
the UI asked for `limit=100` so page 1 looked like the whole catalog.
"""

import os

import pytest
import requests

BASE_URL = os.getenv("BACKEND_URL", "http://localhost:8000")


@pytest.fixture(scope="module")
def headers():
    res = requests.post(
        f"{BASE_URL}/auth/login",
        json={"email": "analyst@retail.ai", "password": "analyst123"},
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _page(headers, **params):
    res = requests.get(f"{BASE_URL}/products", headers=headers, params=params, timeout=60)
    assert res.status_code == 200, res.text
    assert "X-Total-Count" in res.headers, "paginated response must expose its total"
    return res.json(), int(res.headers["X-Total-Count"])


def test_pages_are_disjoint_and_add_up_to_the_total(headers):
    page_size = 40
    seen = []
    offset = 0
    total = None

    while True:
        rows, total = _page(headers, limit=page_size, offset=offset)
        seen.extend((r["sku"], r["store_id"]) for r in rows)
        if len(rows) < page_size:
            break
        offset += page_size
        assert offset < total + page_size, "pagination failed to terminate"

    assert len(seen) == total, f"walked {len(seen)} rows but the header said {total}"
    assert len(set(seen)) == len(seen), "the same (sku, store) appeared on two pages"
    assert total == 100, f"benchmark has 10 SKUs x 10 stores, got {total}"


def test_offset_beyond_the_end_returns_no_rows_but_keeps_the_total(headers):
    rows, total = _page(headers, limit=40, offset=10_000)
    assert rows == []
    assert total == 100, "an out-of-range page must not change the reported total"


def test_search_filter_shrinks_the_total_not_just_the_page(headers):
    """The header has to be the post-filter count, or the pager lies."""
    rows, total = _page(headers, search="WMT-GRO", limit=100, offset=0)
    assert total == 10, f"one SKU x ten stores, got {total}"
    assert len(rows) == total
    assert {r["sku"] for r in rows} == {"WMT-GRO-01"}


def test_cluster_filter_is_counted_before_paging(headers):
    rows, total = _page(headers, cluster=1, limit=5, offset=0)
    assert total > 5, "expected a cluster wide enough to page"
    assert len(rows) == 5
    assert {r["cluster"] for r in rows} == {1}


def test_hard_cap_is_still_enforced(headers):
    rows, _ = _page(headers, limit=999_999, offset=0)
    assert len(rows) <= 250, "the 250-row request cap should still apply"


def test_stores_endpoint_returns_every_store_that_has_sales(headers):
    res = requests.get(f"{BASE_URL}/stores", headers=headers, timeout=60)
    assert res.status_code == 200, res.text
    stores = res.json()
    # The catalog's store filter was hardcoded to eight entries; the benchmark
    # has ten, and stores 9 and 10 were simply not selectable.
    assert [s["store_id"] for s in stores] == list(range(1, 11)), stores
    assert all(s["sales_rows"] > 0 for s in stores), "a store with no sales should not be offered"
    assert all(s["name"] for s in stores)
