-- Q3: stock of a site, with the number of interventions holding each part (Stock page).
-- Every part is listed: a part without a stock row at this site counts as zero.
SELECT p.id AS part_id,
       p.reference,
       p.name,
       coalesce(s.physical_qty, 0) AS physical,
       coalesce(s.reserved_qty, 0) AS reserved,
       coalesce(s.physical_qty - s.reserved_qty, 0) AS available,
       count(DISTINCT r.intervention_id) AS interventions
FROM part p
LEFT JOIN stock s ON s.part_id = p.id AND s.site_id = %(site_id)s
LEFT JOIN reservation_line l ON l.site_id = s.site_id AND l.part_id = s.part_id
LEFT JOIN reservation r ON r.id = l.reservation_id AND r.status = 'active'
GROUP BY p.id, s.physical_qty, s.reserved_qty
ORDER BY p.reference
