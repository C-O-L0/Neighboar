"""Food access on Find a home: blocks of a flat type within budget with an open hawker centre within D metres.

PostgreSQL finds each block's nearest open centre with a LATERAL Haversine probe; MongoDB with a $lookup whose
sub-pipeline runs $geoNear on hawker_centres. Both must return the same blocks, in the same order, with nearest-centre
distances that agree within 1 m, and every distance must be within D and match a Haversine worked out in Python.
"""

import math
from decimal import Decimal

import pytest

from app.repos.mongo.explore import MongoExploreRepo
from app.repos.pg.explore import PgExploreRepo
from app.services.explore import HAWKER_RADII_M, PAGE_SIZE, BlocksQuery, block_filter, window_ending
from app.services.food import EARTH_RADIUS_M, EXCLUDED_STATUS

pytestmark = pytest.mark.integration

TOL = Decimal("1")  # metres


PAGES = 3  # each page re-runs the whole filter, so the comparison reads the first three pages and the totals


def first_pages(repo, query: BlocksQuery, end) -> tuple[int, list]:
    rows, total = [], 0
    for page in range(1, PAGES + 1):
        result = repo.blocks_fit(block_filter(query.model_copy(update={"page": page}), window_ending(end)))
        rows += result.rows
        total = result.total
        if page * PAGE_SIZE >= total:
            break
    return total, rows


def haversine(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(a))


@pytest.fixture(scope="module")
def end(pg_conn):
    return PgExploreRepo(pg_conn).latest_month()


@pytest.fixture(scope="module")
def centres(pg_conn):
    rows = pg_conn.execute(
        "SELECT latitude, longitude FROM hawker_centre WHERE status <> %s", (EXCLUDED_STATUS,)
    ).fetchall()
    return [(float(a), float(b)) for a, b in rows]


@pytest.mark.parametrize("hawker", HAWKER_RADII_M)
@pytest.mark.parametrize("flat_type,budget", [("4 ROOM", "600000"), ("3 ROOM", "450000")])
def test_same_blocks_and_distances_within_1_m(pg_conn, mongo_db, end, centres, hawker, flat_type, budget):
    query = BlocksQuery.model_validate({"flat_type": flat_type, "budget": budget, "hawker": str(hawker)})
    pg_total, pg_rows = first_pages(PgExploreRepo(pg_conn), query, end)
    mongo_total, mongo_rows = first_pages(MongoExploreRepo(mongo_db), query, end)

    assert pg_total == mongo_total and len(pg_rows) == len(mongo_rows) == min(pg_total, PAGES * PAGE_SIZE)
    assert [r.building_id for r in pg_rows] == [r.building_id for r in mongo_rows]
    for a, b in zip(pg_rows, mongo_rows, strict=True):
        assert a.hawker_distance_m is not None and b.hawker_distance_m is not None
        assert abs(a.hawker_distance_m - b.hawker_distance_m) <= TOL, a.building_id
        assert a.hawker_distance_m <= hawker
        nearest = min(haversine(float(a.latitude), float(a.longitude), lat, lon) for lat, lon in centres)
        assert abs(Decimal(repr(nearest)) - a.hawker_distance_m) <= TOL, a.building_id


def test_the_filter_narrows_the_unfiltered_list(pg_conn, end):
    base = BlocksQuery.model_validate({"flat_type": "4 ROOM", "budget": "600000"})
    total, rows = first_pages(PgExploreRepo(pg_conn), base, end)
    assert total > 0
    assert all(r.hawker_distance_m is None for r in rows)
    previous = 0
    for d in HAWKER_RADII_M:  # a larger D can only add blocks
        filtered, _ = first_pages(PgExploreRepo(pg_conn), base.model_copy(update={"hawker": d}), end)
        assert previous <= filtered <= total
        previous = filtered
