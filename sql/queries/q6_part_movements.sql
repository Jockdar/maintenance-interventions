-- Q6: movements of a part at a site, with the stock after each one (Stock page, Movements).
-- SUM ... OVER adds up all the movements from the first one to the current row.
-- PostgreSQL computes it before LIMIT, so the totals are right on every page.
-- The order is the ID: movements of a part wait for the same stock row, one after the other.
SELECT m.created_at,
       m.kind,
       m.physical_delta,
       m.reserved_delta,
       sum(m.physical_delta) OVER so_far AS physical,
       sum(m.reserved_delta) OVER so_far AS reserved,
       u.full_name AS author_name,
       i.id AS intervention_id,
       i.title AS intervention_title
FROM stock_movement m
JOIN app_user u ON u.id = m.author_id
LEFT JOIN reservation r ON r.id = m.reservation_id
LEFT JOIN intervention i ON i.id = r.intervention_id
WHERE m.site_id = %(site_id)s AND m.part_id = %(part_id)s
WINDOW so_far AS (ORDER BY m.id)
ORDER BY m.id DESC
LIMIT %(limit)s OFFSET %(offset)s
