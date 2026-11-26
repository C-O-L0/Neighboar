-- View-based security for buyer accounts (Lec01 p.28, Lec03 p.36).
-- Applied by db/migrate.py as neighboar_owner, inside one transaction.
--
-- buyer holds each account's argon2id password_hash. app_ro (the benchmark's read-only identity) has no reason to see
-- it, so it loses SELECT on the table and reads v_buyer_public instead: every column except password_hash. app_rw
-- and app_admin keep SELECT on buyer, because signing in has to read the hash. SELECT on the view comes from the
-- default privileges (db/migrate.py), so all three roles can read it; the pages' read-only account queries use it.

CREATE VIEW v_buyer_public AS
SELECT buyer_id, email, display_name, is_admin, created_at, last_active_at
FROM buyer;
COMMENT ON VIEW v_buyer_public IS 'Buyer accounts without password_hash; app_ro reads this instead of buyer (Lec03 p.36).';

REVOKE SELECT ON buyer FROM app_ro;
GRANT SELECT ON v_buyer_public TO app_ro;  -- also a default privilege; stated here because it replaces the table grant
