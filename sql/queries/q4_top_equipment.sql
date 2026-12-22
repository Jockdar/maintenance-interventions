-- Q4: equipment with the most interventions over the last N days (Reference data page).
-- The CTE "recent" first counts per equipment. The names are then added to these rows only.
WITH recent AS (
    SELECT equipment_id,
           count(*) AS interventions,
           max(created_at) AS last_created_at
    FROM intervention
    WHERE created_at >= now() - make_interval(days => %(days)s)
    GROUP BY equipment_id
)
SELECT s.name AS site_name,
       e.code,
       e.name,
       recent.interventions,
       recent.last_created_at
FROM recent
JOIN equipment e ON e.id = recent.equipment_id
JOIN site s ON s.id = e.site_id
ORDER BY recent.interventions DESC, recent.last_created_at DESC, e.id
LIMIT 10
