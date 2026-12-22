-- Q2: one intervention with its equipment, site, technician and closure state (page of an intervention).
SELECT i.id,
       i.external_ref,
       i.title,
       i.description,
       i.priority,
       i.status,
       i.created_at,
       s.id AS site_id,
       s.code AS site_code,
       s.name AS site_name,
       e.code AS equipment_code,
       e.name AS equipment_name,
       e.category AS equipment_category,
       i.technician_id,
       t.full_name AS technician_name,
       c.status AS closure_status,
       c.created_at AS closure_started_at,
       u.full_name AS closure_author_name
FROM intervention i
JOIN equipment e ON e.id = i.equipment_id
JOIN site s ON s.id = e.site_id
LEFT JOIN technician t ON t.id = i.technician_id
LEFT JOIN closure_operation c ON c.intervention_id = i.id
LEFT JOIN app_user u ON u.id = c.author_id
WHERE i.id = %(intervention_id)s
