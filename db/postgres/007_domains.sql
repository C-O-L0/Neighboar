-- Domains for prices and postal codes (Lec03 p.33, CREATE DOMAIN). The schema is in BCNF: docs/normalisation.md
-- gives the functional dependencies and the check for each of the 13 tables.
-- Applied by db/migrate.py as neighboar_owner, inside one transaction.
--
-- A domain is a named type with its own CHECK, so the rule lives with the type and every column that uses it
-- enforces it the same way:
--   price        NUMERIC(9,2), above 0                 resale_transaction.resale_price
--   postal_code  CHAR(6), exactly six digits           hawker_centre.postal_code
-- The domains replace the column CHECKs that said the same thing (resale_transaction_resale_price_check,
-- hawker_centre_postal_code_check), so a bad value reports the domain's constraint, not two at once.
--
-- PostgreSQL refuses to change the type of a column that a view uses. resale_price is read by v_transaction_detail,
-- v_town_year_stats and mv_town_month_stats (002_views.sql; v_building_units reads no price and stays). They are
-- dropped here and recreated unchanged (same text, same unique index, then a refresh), all in this one transaction,
-- so no other session ever sees them missing.
-- Default privileges give app_rw, app_admin and app_ro SELECT on the recreated views again.

CREATE DOMAIN price AS NUMERIC(9,2)
    CONSTRAINT price_positive CHECK (VALUE > 0);
COMMENT ON DOMAIN price IS 'A sale price in dollars and cents, above 0 (Lec03 p.33).';

CREATE DOMAIN postal_code AS CHAR(6)
    CONSTRAINT postal_code_six_digits CHECK (VALUE ~ '^[0-9]{6}$');
COMMENT ON DOMAIN postal_code IS 'A Singapore postal code: exactly six digits (Lec03 p.33).';

-- ------------------------------------------------------------------ views that read resale_price

DROP MATERIALIZED VIEW mv_town_month_stats;  -- also drops its unique index mv_town_month_stats_key
DROP VIEW v_town_year_stats;
DROP VIEW v_transaction_detail;

-- ------------------------------------------------------------------ columns

ALTER TABLE resale_transaction DROP CONSTRAINT resale_transaction_resale_price_check;
ALTER TABLE resale_transaction ALTER COLUMN resale_price TYPE price;

ALTER TABLE hawker_centre DROP CONSTRAINT hawker_centre_postal_code_check;
ALTER TABLE hawker_centre ALTER COLUMN postal_code TYPE postal_code;

-- ------------------------------------------------------------------ views, recreated as in 002_views.sql

-- One row per sale with every lookup resolved. Search and the building page read this.
CREATE VIEW v_transaction_detail AS
SELECT
    t.txn_id,
    t.txn_month,
    t.building_id,
    b.block,
    b.street,
    tw.town_id,
    tw.name                                              AS town,
    t.flat_type_id,
    ft.name                                              AS flat_type,
    t.flat_model_id,
    fm.name                                              AS flat_model,
    t.storey_min,
    t.storey_max,
    lpad(t.storey_min::text, 2, '0') || ' TO ' || lpad(t.storey_max::text, 2, '0') AS storey_range,
    t.floor_area_sqm,
    b.lease_commence_year,
    t.remaining_lease_months,
    t.resale_price,
    round(t.resale_price / t.floor_area_sqm, 2)          AS price_psm,
    t.source
FROM resale_transaction t
JOIN building   b  ON b.building_id = t.building_id
JOIN town       tw ON tw.town_id = b.town_id
JOIN flat_type  ft ON ft.flat_type_id = t.flat_type_id
JOIN flat_model fm ON fm.flat_model_id = t.flat_model_id;

-- Live yearly figures per town and flat type (no materialisation; for comparison with the MV).
CREATE VIEW v_town_year_stats AS
SELECT
    b.town_id,
    t.flat_type_id,
    EXTRACT(YEAR FROM t.txn_month)::int                                  AS year,
    count(*)::int                                                        AS n,
    percentile_disc(0.5) WITHIN GROUP (ORDER BY t.resale_price)          AS median_price,
    round(avg(t.resale_price), 2)                                        AS avg_price,
    round(avg(t.resale_price / t.floor_area_sqm), 2)                     AS avg_psm
FROM resale_transaction t
JOIN building b ON b.building_id = t.building_id
GROUP BY b.town_id, t.flat_type_id, EXTRACT(YEAR FROM t.txn_month);

-- Monthly figures per town and flat type. Created empty: the first population is a
-- plain REFRESH (done by etl/load_pg.py through refresh_town_stats), later ones run
-- CONCURRENTLY, which needs the unique index below.
CREATE MATERIALIZED VIEW mv_town_month_stats AS
SELECT
    b.town_id,
    t.flat_type_id,
    t.txn_month                                                          AS month,
    count(*)::int                                                        AS n,
    -- Lower median: an observed price (element floor((n-1)/2)), the same rule as db/mongo/stats.py.
    percentile_disc(0.5) WITHIN GROUP (ORDER BY t.resale_price)          AS median_price,
    round(avg(t.resale_price / t.floor_area_sqm), 2)                     AS avg_psm
FROM resale_transaction t
JOIN building b ON b.building_id = t.building_id
GROUP BY b.town_id, t.flat_type_id, t.txn_month
WITH NO DATA;

CREATE UNIQUE INDEX mv_town_month_stats_key ON mv_town_month_stats (town_id, flat_type_id, month);

-- The view was created WITH NO DATA in 002; populate it now so the pages keep working without a reload. On an
-- empty database this is an empty refresh, and later refreshes run CONCURRENTLY through refresh_town_stats().
REFRESH MATERIALIZED VIEW mv_town_month_stats;
