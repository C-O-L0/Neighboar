"""Admin sale writes in PostgreSQL (app_admin only): record, delete, list, and the town-figures refresh.

app_admin writes sales only through v_admin_sale (008_admin_sale_view.sql), an updatable view over resale_transaction
WHERE source = 'admin' WITH CHECK OPTION (Lec03 p.38): an insert must be an admin sale, and a delete reaches admin
sales only, so a loaded (snapshot) sale is NOT_FOUND here.

A write is one transaction on an autocommit connection (`conn.transaction()` issues a real BEGIN). Trigger (a)
(`check_resale_transaction`) runs inside the INSERT. The materialised view is refreshed by `refresh()`, a separate
statement after the commit, so the service can time it on its own and a failed refresh leaves the sale committed.
"""

from __future__ import annotations

from psycopg import Connection
from psycopg.errors import CheckViolation, ForeignKeyViolation

from app.repos.dto import (
    BuildingRef,
    Figures,
    ImportedRow,
    ImportReport,
    NewSale,
    RejectedRow,
    SaleOutcome,
    SaleResult,
    SaleRow,
)
from etl.clean import FLAT_MODEL_IDS, FLAT_TYPE_IDS

_FIND_BUILDING = "SELECT building_id, block, street FROM building WHERE block = %s AND street = %s"
_INSERT = """
INSERT INTO v_admin_sale
    (building_id, flat_type_id, flat_model_id, txn_month, storey_min, storey_max,
     floor_area_sqm, remaining_lease_months, resale_price, source)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, 'admin')
RETURNING txn_id
"""
_DELETE = "DELETE FROM v_admin_sale WHERE txn_id = %s RETURNING building_id"
_BUILDING_OF = "SELECT building_id FROM v_admin_sale WHERE txn_id = %s"
_FIGURES = """
SELECT (SELECT count(*) FROM resale_transaction),
       count(*),
       percentile_disc(0.5) WITHIN GROUP (ORDER BY resale_price)
FROM resale_transaction
WHERE building_id = %s
"""
_ADMIN_SALES = """
SELECT txn_id, txn_month, town, block, street, building_id, flat_type, flat_model, storey_min, storey_max,
       floor_area_sqm, lease_commence_year, remaining_lease_months, resale_price
FROM v_transaction_detail
WHERE source = 'admin'
ORDER BY txn_id DESC
LIMIT %s
"""
_BUILDING_FK = "resale_transaction_building_id_fkey"


def _params(sale: NewSale) -> tuple:
    return (
        sale.building_id,
        FLAT_TYPE_IDS[sale.flat_type],
        FLAT_MODEL_IDS[sale.flat_model],
        sale.txn_month,
        sale.storey_min,
        sale.storey_max,
        sale.floor_area_sqm,
        sale.remaining_lease_months,
        sale.resale_price,
    )


class _Abort(Exception):
    """Raised inside the transaction on purpose (the forced-failure demo) so that it rolls back."""

    def __init__(self, txn_id: int | None):
        self.txn_id = txn_id


class PgAdminRepo:
    """Built around one autocommit app_admin connection (docs/conventions.md, section 3)."""

    def __init__(self, conn: Connection):
        self.conn = conn

    def find_building(self, block: str, street: str) -> BuildingRef | None:
        row = self.conn.execute(_FIND_BUILDING, (block, street)).fetchone()
        return None if row is None else BuildingRef(*row)

    def figures(self, building_id: int) -> Figures:
        total, block_sales, median = self.conn.execute(_FIGURES, (building_id,)).fetchone()
        return Figures(total, block_sales, median)

    def record(self, sale: NewSale, simulate_failure: bool = False) -> SaleResult:
        before = self.figures(sale.building_id) if simulate_failure else None
        params = _params(sale)
        try:
            with self.conn.transaction():
                txn_id = self.conn.execute(_INSERT, params).fetchone()[0]
                if simulate_failure:
                    raise _Abort(txn_id)
        except _Abort as abort:  # the transaction block has already rolled back
            return SaleResult(SaleOutcome.OK, abort.txn_id, before=before, after=self.figures(sale.building_id))
        except CheckViolation as exc:  # trigger (a), or a CHECK the app should already have caught
            return SaleResult(SaleOutcome.REJECTED, reason=exc.diag.message_primary)
        except ForeignKeyViolation as exc:
            if exc.diag.constraint_name == _BUILDING_FK:  # the block was deleted since the lookup
                return SaleResult(SaleOutcome.NO_SUCH_BUILDING)
            raise
        return SaleResult(SaleOutcome.OK, txn_id)

    def delete(self, txn_id: int, simulate_failure: bool = False) -> SaleResult:
        before = None
        building_id = None
        if simulate_failure:
            row = self.conn.execute(_BUILDING_OF, (txn_id,)).fetchone()
            if row is None:
                return SaleResult(SaleOutcome.NOT_FOUND)
            building_id = row[0]
            before = self.figures(building_id)
        try:
            with self.conn.transaction():
                row = self.conn.execute(_DELETE, (txn_id,)).fetchone()
                if row is None:
                    return SaleResult(SaleOutcome.NOT_FOUND)  # nothing deleted, so nothing to commit
                if simulate_failure:
                    raise _Abort(txn_id)
        except _Abort:
            return SaleResult(SaleOutcome.OK, txn_id, before=before, after=self.figures(building_id))
        return SaleResult(SaleOutcome.OK, txn_id)

    def refresh(self) -> None:
        """Refresh mv_town_month_stats via the SECURITY DEFINER function, as its own statement outside a transaction."""
        self.conn.execute("SELECT refresh_town_stats()")

    def admin_sales(self, limit: int) -> list[SaleRow]:
        return [SaleRow(*r) for r in self.conn.execute(_ADMIN_SALES, (limit,)).fetchall()]

    def import_sales(self, rows: list[tuple[int, NewSale]]) -> ImportReport:
        """Import (row number, sale) pairs in one transaction with a SAVEPOINT per row (Lec07 p.10).

        A row the database refuses (a CHECK, the price domain or trigger (a)) is rolled back to its own savepoint and
        reported with the rule's name or the trigger's message; the transaction carries on, and every row that went
        in commits together at the end. The town figures are refreshed afterwards by the service, as for a record.
        """
        accepted: list[ImportedRow] = []
        rejected: list[RejectedRow] = []
        with self.conn.transaction():
            for row, sale in rows:
                self.conn.execute("SAVEPOINT import_row")
                try:
                    txn_id = self.conn.execute(_INSERT, _params(sale)).fetchone()[0]
                except CheckViolation as exc:  # a CHECK or domain names its constraint; the trigger has a message
                    self.conn.execute("ROLLBACK TO SAVEPOINT import_row")
                    name = exc.diag.constraint_name
                    rejected.append(RejectedRow(row, f"violates {name}" if name else exc.diag.message_primary))
                except ForeignKeyViolation:  # the block was deleted since the lookup
                    self.conn.execute("ROLLBACK TO SAVEPOINT import_row")
                    rejected.append(RejectedRow(row, "there is no such block"))
                else:
                    self.conn.execute("RELEASE SAVEPOINT import_row")
                    accepted.append(ImportedRow(row, txn_id))
        return ImportReport(accepted, rejected)
