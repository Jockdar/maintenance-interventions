-- Q1: interventions with combined filters, newest first (Interventions page).
-- The code replaces the FILTERS line with "AND ..." clauses taken from a fixed list.
SELECT i.id,
       i.title,
       i.priority,
       i.status,
       i.created_at,
       s.code AS site_code,
       e.code AS equipment_code,
       e.name AS equipment_name,
       t.full_name AS technician_name,
       c.id IS NOT NULL AS closure_pending
FROM intervention i
JOIN equipment e ON e.id = i.equipment_id
JOIN site s ON s.id = e.site_id
LEFT JOIN technician t ON t.id = i.technician_id
LEFT JOIN closure_operation c ON c.intervention_id = i.id AND c.status = 'pending'
WHERE true
/* FILTERS */
ORDER BY i.created_at DESC, i.id DESC
LIMIT %(limit)s OFFSET %(offset)s
