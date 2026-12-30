"""Jalankan: TEST_DATABASE_URL=... pytest  (pakai database KOSONG khusus tes)."""
import os
from pathlib import Path

import psycopg
import pytest
import requests

from src import acquire

SCHEMA = (Path(__file__).parents[1] / "sql/schema.sql").read_text()


class Resp:
    def __init__(self, status=200, value=100):
        self.status_code, self.value = status, value

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        return {"data": [{"cmdCode": "1511", "cmdDesc": "Palm oil", "primaryValue": self.value}]}


class Session:
    def __init__(self, fail_partner=None, value=100):
        self.fail_partner, self.value = fail_partner, value

    def get(self, url, params, **kw):
        if params["partnerCode"] == self.fail_partner:
            return Resp(401)
        return Resp(value=self.value)


@pytest.fixture
def conn():
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("TEST_DATABASE_URL belum diisi")
    with psycopg.connect(dsn, autocommit=True) as c:
        c.execute("DROP VIEW IF EXISTS v_common_hs; DROP TABLE IF EXISTS trade_data, acquisition_log")
        c.execute(SCHEMA)
        yield c


def count(conn):
    return conn.execute("SELECT count(*) FROM trade_data").fetchone()[0]


def go(conn, session, tmp_path, **kw):
    return acquire.run(conn, session, "k", years=[2024], raw_dir=tmp_path, delay=0, **kw)


def test_partial_failure_resume_and_no_duplicates(conn, tmp_path):
    first = go(conn, Session(fail_partner=156), tmp_path)
    assert (first["success"], first["failed"], count(conn)) == (8, 2, 8)
    second = go(conn, Session(), tmp_path)  # hanya yang gagal diambil ulang
    assert (second["success"], second["skipped"], count(conn)) == (2, 8, 10)
    go(conn, Session(value=200), tmp_path, refresh=True)
    assert count(conn) == 10
    assert conn.execute("SELECT min(trade_value) FROM trade_data").fetchone()[0] == 200


def test_retry_then_success():
    responses = iter([Resp(429), Resp(200)])

    class Flaky:
        def get(self, *a, **kw):
            return next(responses)

    assert acquire.fetch(Flaky(), "k", 156, 2024, "X", sleep=lambda s: None)["data"]
