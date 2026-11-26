"""Town rankings (PR section 4) through the running web app: validation, both databases, demo-mode timing."""

import os
import re

import httpx
import pytest

from tests.integration.web import DEMO

BASE = os.environ.get("NEIGHBOAR_URL", "http://127.0.0.1:8000")
pytestmark = pytest.mark.integration

MAIN = re.compile(r'<main id="main" class="page">(.*?)</main>', re.S)
TIMING = re.compile(r"<li>([^<]+): [\d.]+ ms on (PostgreSQL|MongoDB) \(query and fetch\)</li>")
ROW = re.compile(r"<tr><td data-label=\"Rank\">(\d+)</td><td data-label=\"Town\">([^<]+)</td>")


def get(path, **kw):
    kw.setdefault("cookies", DEMO)
    return httpx.get(f"{BASE}{path}", timeout=60, **kw)


def main_of(resp):
    return re.sub(r"\s+", " ", MAIN.search(resp.text).group(1)).strip()


def test_first_visit_shows_the_empty_form():
    resp = get("/rankings")
    assert resp.status_code == 200
    assert "<form" in resp.text and 'role="alert"' not in resp.text and "<table" not in resp.text
    assert not TIMING.findall(resp.text)


@pytest.mark.parametrize(
    "query,message",
    [
        ("flat_type=4+ROOM", "Year is required."),
        ("year=2016", "Year must be a whole number from 2017 to 2026."),
        ("year=abcd", "Year must be a whole number from 2017 to 2026."),
        ("year=2022&flat_type=9+ROOM", "Flat type must be one of the listed flat types."),
    ],
)
@pytest.mark.parametrize("db", ["pg", "mongo"])
def test_bad_input_is_422_with_a_message_and_no_query(query, message, db):
    resp = get(f"/rankings?{query}&db={db}")
    assert resp.status_code == 422
    assert 'role="alert"' in resp.text and message in main_of(resp)
    assert not TIMING.findall(resp.text)


def test_both_databases_rank_the_same_towns_and_demo_mode_shows_the_timing():
    pages = {db: get(f"/rankings?year=2022&flat_type=4+ROOM&db={db}") for db in ("pg", "mongo")}
    ranks = {}
    for db, resp in pages.items():
        assert resp.status_code == 200
        ranks[db] = ROW.findall(resp.text)
        assert ranks[db], db
        assert ranks[db][0][0] == "1"
        label = "PostgreSQL" if db == "pg" else "MongoDB"
        assert ("rankings", label) in TIMING.findall(resp.text)
    assert ranks["pg"] == ranks["mongo"]


def test_menu_marks_rankings_as_the_current_page():
    assert 'href="/rankings" aria-current="page"' in get("/rankings").text
