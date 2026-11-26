-- Admin sale writes go through an updatable view with WITH CHECK OPTION (Lec03 p.38).
-- Applied by db/migrate.py as neighboar_owner, inside one transaction.
--
-- v_admin_sale is every column of resale_transaction, restricted to source = 'admin'. It is a simple view over one
-- table, so PostgreSQL can INSERT and DELETE through it; WITH CASCADED CHECK OPTION refuses any row the view would
-- not show, so an insert through it with source = 'snapshot' fails (SQLSTATE 44000), and a DELETE through it can
-- reach admin rows only. The source column defaults to 'admin' in the view.
--
-- app_admin loses INSERT, UPDATE and DELETE on the base table and gets INSERT and DELETE on the view instead, so the
-- admin pages can neither change nor delete a loaded (snapshot) sale. Trigger (a) on resale_transaction still runs
-- for inserts through the view, and mv_town_month_stats is still refreshed by refresh_town_stats() afterwards.
-- SELECT on the view comes from the default privileges (db/migrate.py).

CREATE VIEW v_admin_sale AS
SELECT txn_id, building_id, flat_type_id, flat_model_id, txn_month, storey_min, storey_max,
       floor_area_sqm, remaining_lease_months, resale_price, source
FROM resale_transaction
WHERE source = 'admin'
WITH CASCADED CHECK OPTION;

ALTER VIEW v_admin_sale ALTER COLUMN source SET DEFAULT 'admin';
COMMENT ON VIEW v_admin_sale IS 'Admin-recorded sales; the only way app_admin writes sales (WITH CHECK OPTION, Lec03 p.38).';

REVOKE INSERT, UPDATE, DELETE ON resale_transaction FROM app_admin;
GRANT INSERT, DELETE ON v_admin_sale TO app_admin;
