"""Stock rules: reserve, release, consume, receive and adjust parts.

Lock order, the same everywhere: the intervention, its closure operation,
then the stock rows sorted by site and part.
"""

from app.repositories import sql_interventions, sql_reference, sql_stock
from app.services.errors import BusinessError
from app.services.shared import Result, lock_intervention, refuse_if_closure_pending

PAGE_SIZE = 20


def site_stock(pool, site_id) -> list[dict]:
    with pool.connection() as conn:
        return sql_stock.site_stock(conn, site_id)


def part_movements(pool, site_id, part_id, page: int = 1) -> dict:
    """One page of movements. One extra row is read to know if a next page exists."""
    with pool.connection() as conn:
        rows = sql_stock.part_movements(
            conn, site_id, part_id, limit=PAGE_SIZE + 1, offset=(page - 1) * PAGE_SIZE
        )
    return {"rows": rows[:PAGE_SIZE], "page": page, "has_next": len(rows) > PAGE_SIZE}


# Reservations ----------------------------------------------------------------


def reserve(pool, intervention_id, *, reservation_id, lines, author_id) -> Result:
    """Reserves all the lines, or nothing. Each line has a part_id and a quantity."""
    quantities = _add_up(lines)
    with pool.connection() as conn:
        if _already_reserved(conn, reservation_id, intervention_id, quantities):
            return Result(intervention_id, already_done=True)

        intervention = lock_intervention(conn, intervention_id)
        refuse_if_closure_pending(
            conn, intervention_id, "parts cannot be reserved. No parts were reserved."
        )
        if intervention["status"] not in ("assigned", "in_progress"):
            raise BusinessError(
                "reservation_refused",
                f"This intervention is {intervention['status'].replace('_', ' ')}. Parts can be "
                "reserved only when it is assigned or in progress. No parts were reserved.",
            )
        # Check again: the same form may have been processed while we waited for the lock.
        if _already_reserved(conn, reservation_id, intervention_id, quantities):
            return Result(intervention_id, already_done=True)

        site_id = sql_interventions.get_site_id(conn, intervention_id)
        rows = sql_stock.lock_rows(conn, site_id, list(quantities))
        _refuse_if_short(conn, rows, quantities)

        if not sql_stock.insert_reservation(conn, reservation_id, intervention_id, author_id):
            raise _different_content()
        for part_id, quantity in sorted(quantities.items()):
            sql_stock.insert_reservation_line(conn, reservation_id, site_id, part_id, quantity)
            sql_stock.change(
                conn,
                site_id=site_id,
                part_id=part_id,
                kind="reserve",
                physical_delta=0,
                reserved_delta=quantity,
                operation_key=reservation_id,
                reservation_id=reservation_id,
                author_id=author_id,
            )
        return Result(intervention_id)


def release_parts(conn, intervention_id, author_id) -> None:
    """Cancellation: the reserved parts become available again."""
    _end_reservations(conn, intervention_id, author_id, "release", "released")


def consume_parts(conn, intervention_id, author_id) -> None:
    """Closure: the reserved parts leave the stock."""
    _end_reservations(conn, intervention_id, author_id, "consume", "consumed")


def _end_reservations(conn, intervention_id, author_id, kind, status) -> None:
    """Ends all the active reservations, in the transaction of the caller.

    The caller has already locked the intervention, so no reservation can be added.
    """
    sql_stock.lock_reserved_rows(conn, intervention_id)
    for line in sql_stock.active_lines(conn, intervention_id):
        sql_stock.change(
            conn,
            site_id=line["site_id"],
            part_id=line["part_id"],
            kind=kind,
            physical_delta=-line["quantity"] if kind == "consume" else 0,
            reserved_delta=-line["quantity"],
            operation_key=line["reservation_id"],
            reservation_id=line["reservation_id"],
            author_id=author_id,
        )
    sql_stock.end_active_reservations(conn, intervention_id, status)


def _add_up(lines) -> dict[int, int]:
    """{part_id: quantity}. The same part on two lines is added up before checking."""
    quantities = {}
    for line in lines:
        if line["quantity"] <= 0:
            raise BusinessError(
                "invalid_quantity", "Each quantity must be at least 1. No parts were reserved."
            )
        quantities[line["part_id"]] = quantities.get(line["part_id"], 0) + line["quantity"]
    if not quantities:
        raise BusinessError("no_part", "No part was chosen. No parts were reserved.")
    return quantities


def _already_reserved(conn, reservation_id, intervention_id, quantities) -> bool:
    existing = sql_stock.find_reservation(conn, reservation_id)
    if existing is None:
        return False
    if existing != {"intervention_id": intervention_id, "quantities": quantities}:
        raise _different_content()
    return True


def _different_content() -> BusinessError:
    return BusinessError(
        "reservation_id_reused",
        "This form was already used for another reservation. No other parts were reserved.",
    )


def _refuse_if_short(conn, rows, quantities) -> None:
    """Refuses with the list of every short part. A missing stock row counts as zero."""
    available = {row["part_id"]: row["physical_qty"] - row["reserved_qty"] for row in rows}
    parts = {part["id"]: part for part in sql_reference.get_parts(conn, list(quantities))}
    if len(parts) < len(quantities):
        raise BusinessError("part_not_found", "A part does not exist. No parts were reserved.")
    shortages = [
        {
            "part_id": part_id,
            "reference": parts[part_id]["reference"],
            "name": parts[part_id]["name"],
            "requested": quantity,
            "available": available.get(part_id, 0),
        }
        for part_id, quantity in quantities.items()
        if quantity > available.get(part_id, 0)
    ]
    if shortages:
        listed = "; ".join(
            f"{s['name']} ({s['reference']}): {s['requested']} requested, {s['available']} available"
            for s in shortages
        )
        raise BusinessError(
            "parts_short",
            f"Reservation refused. {listed}. No parts were reserved.",
            {"shortages": shortages},
        )


# Receipts and adjustments ----------------------------------------------------


def receive(pool, *, operation_key, site_id, part_id, quantity, author_id) -> bool:
    """Adds received parts to the stock. Returns True if it was already done."""
    if quantity <= 0:
        raise BusinessError(
            "invalid_quantity", "The received quantity must be at least 1. Nothing was changed."
        )
    return _change_physical(pool, "receipt", operation_key, site_id, part_id, quantity, author_id)


def adjust(pool, *, operation_key, site_id, part_id, quantity, author_id) -> bool:
    """Corrects the physical stock by a positive or negative quantity.

    Returns True if it was already done.
    """
    if quantity == 0:
        raise BusinessError("invalid_quantity", "The change cannot be 0. Nothing was changed.")
    return _change_physical(
        pool, "adjustment", operation_key, site_id, part_id, quantity, author_id
    )


def _change_physical(pool, kind, operation_key, site_id, part_id, quantity, author_id) -> bool:
    operation = {
        "site_id": site_id, "part_id": part_id, "kind": kind, "physical_delta": quantity,
    }
    with pool.connection() as conn:
        parts = sql_reference.get_parts(conn, [part_id])
        site = sql_reference.get_site(conn, site_id)
        if not parts or site is None:
            raise BusinessError(
                "part_not_found", "This site or part does not exist. Nothing was changed."
            )
        sql_stock.create_missing_row(conn, site_id, part_id)
        [row] = sql_stock.lock_rows(conn, site_id, [part_id])

        # Checked after the lock, so that a double click is always seen.
        existing = sql_stock.find_movement(conn, operation_key)
        if existing == operation:
            return True
        if existing is not None:
            raise BusinessError(
                "operation_key_reused",
                "This form was already used for another stock change. Nothing was changed.",
            )

        remaining = row["physical_qty"] + quantity
        if remaining < row["reserved_qty"]:
            raise BusinessError(
                "below_reserved",
                f"Adjustment refused. {parts[0]['name']} at {site['name']} has "
                f"{row['physical_qty']} in stock and {row['reserved_qty']} reserved: "
                f"a change of {quantity} would leave {remaining}. Nothing was changed.",
            )
        sql_stock.change(
            conn,
            site_id=site_id,
            part_id=part_id,
            kind=kind,
            physical_delta=quantity,
            reserved_delta=0,
            operation_key=operation_key,
            author_id=author_id,
        )
        return False
