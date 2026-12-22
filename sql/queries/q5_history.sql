-- Q5: history of an intervention, with the time spent in each status (page of an intervention).
-- LEAD reads the date of the next event: a status lasts until the next one begins.
-- The current status has no next event, so it counts until now.
-- A final status has no duration.
SELECT ev.from_status,
       ev.to_status,
       ev.reason,
       ev.created_at,
       u.full_name AS author_name,
       CASE WHEN ev.to_status NOT IN ('closed', 'cancelled') THEN
           coalesce(lead(ev.created_at) OVER (ORDER BY ev.id), clock_timestamp()) - ev.created_at
       END AS duration
FROM status_event ev
JOIN app_user u ON u.id = ev.author_id
WHERE ev.intervention_id = %(intervention_id)s
ORDER BY ev.id
