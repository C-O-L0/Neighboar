"""Import sales from CSV (Lec07 p.10): PostgreSQL's SAVEPOINT per row against MongoDB's validate-then-write transaction.

Both repos get the same rows: good ones and one bad row per rule (the price domain, trigger (a) twice, and each
table CHECK on the sale's values). They must accept and reject the same rows, give the same reason for each
rejected row, and leave the same sales behind. AdminCleanup puts both databases back afterwards.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from app.repos.mongo.admin import MongoAdminRepo
from app.repos.pg.admin import PgAdminRepo
from etl.clean import FLAT_TYPE_IDS
from tests.equivalence.cases import admin_plan, admin_sale
from tests.equivalence.test_admin_sales import sales_multiset

pytestmark = pytest.mark.integration


@pytest.fixture
def repos(settle, admin_mongo_db):
    return PgAdminRepo(settle), MongoAdminRepo(admin_mongo_db)


def import_rows(plan):
    good = admin_sale(plan, plan.a_id, "611111.11")
    return [
        (1, good),
        (2, replace(good, resale_price=Decimal("0.00"))),  # the price domain
        (3, replace(good, storey_min=5, storey_max=3)),  # storey_band
        (4, admin_sale(plan, plan.b_id, "522222.22")),  # good, another block
        (5, replace(good, floor_area_sqm=Decimal("400.0"))),  # floor area CHECK
        (6, replace(good, remaining_lease_months=1189)),  # remaining lease CHECK
        (7, replace(good, flat_type="STUDIO APARTMENT")),  # trigger (a): not a resale type
        (8, replace(good, txn_month=date(plan.a_year_completed - 1, 1, 1))),  # trigger (a): before completion
        (9, replace(good, resale_price=Decimal("633333.33"))),  # good, after the failures
    ]


def test_both_databases_accept_and_reject_the_same_rows_for_the_same_reasons(
    repos, pg_conn, mongo_db, admin_mongo_db, admin_cleanup
):
    pg, mongo = repos
    plan = admin_plan(pg_conn)
    admin_cleanup.watch(plan.a_id)
    admin_cleanup.watch(plan.b_id)
    rows = import_rows(plan)
    counter_before = admin_mongo_db.counters.find_one({"_id": "txn"})["seq"]

    a, b = pg.import_sales(rows), mongo.import_sales(rows)

    assert [r.row for r in a.accepted] == [r.row for r in b.accepted] == [1, 4, 9]
    assert [(r.row, r.reason) for r in a.rejected] == [(r.row, r.reason) for r in b.rejected]
    assert dict((r.row, r.reason) for r in a.rejected) == {
        2: "violates price_positive",
        3: "violates storey_band",
        5: "violates resale_transaction_floor_area_sqm_check",
        6: "violates resale_transaction_remaining_lease_months_check",
        7: f"flat type {FLAT_TYPE_IDS['STUDIO APARTMENT']} is not sold on the resale market",
        8: f"sale in {plan.a_year_completed - 1}-01 predates block completion in {plan.a_year_completed}",
    }
    # Only the accepted rows were written: three committed admin sales in each database, three counter values.
    assert admin_mongo_db.counters.find_one({"_id": "txn"})["seq"] == counter_before + 3
    pg_set, mongo_set = sales_multiset(pg_conn, mongo_db, (plan.a_id, plan.b_id))
    assert pg_set == mongo_set
    prices = sorted(k[3] for k in pg_set if k[4] == "admin")
    assert prices == [Decimal("522222.22"), Decimal("611111.11"), Decimal("633333.33")]


def test_an_import_with_only_bad_rows_writes_nothing(repos, pg_conn, admin_mongo_db, admin_cleanup):
    pg, mongo = repos
    plan = admin_plan(pg_conn)
    bad = [row for row in import_rows(plan) if row[0] in (2, 3, 7)]
    total = pg_conn.execute("SELECT count(*) FROM resale_transaction").fetchone()[0]
    counter_before = admin_mongo_db.counters.find_one({"_id": "txn"})["seq"]
    a, b = pg.import_sales(bad), mongo.import_sales(bad)
    assert a.accepted == b.accepted == []
    assert [r.row for r in a.rejected] == [r.row for r in b.rejected] == [2, 3, 7]
    assert pg_conn.execute("SELECT count(*) FROM resale_transaction").fetchone()[0] == total
    assert admin_mongo_db.counters.find_one({"_id": "txn"})["seq"] == counter_before
