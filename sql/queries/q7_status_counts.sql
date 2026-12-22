-- Q7: number of interventions in each status, for the tabs of the Interventions page.
-- The code replaces the FILTERS line with the same clauses as Q1, except the status:
-- each tab must show its own count whatever the selected tab is.
SELECT i.status, count(*) AS total
FROM intervention i
JOIN equipment e ON e.id = i.equipment_id
WHERE true
/* FILTERS */
GROUP BY i.status
