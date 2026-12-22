-- Large data set for the execution plan of Q1. Never run it on the demo database:
-- scripts/explain_postgres.py runs it in its own database, after 001_schema.sql.
-- 50,000 interventions over three years: most are closed, and only recent ones are active.
-- The history and the stock are not generated, because Q1 does not read them.

SELECT setseed(0.2026);  -- the same data each time

INSERT INTO app_user (username, full_name) VALUES ('plan', 'Plan user');

INSERT INTO site (code, name)
SELECT 'SITE-' || n, 'Site ' || n FROM generate_series(1, 4) AS n;

INSERT INTO equipment (site_id, code, name, category)
SELECT site.id, 'EQ-' || n, 'Equipment ' || n, 'pump'
FROM site CROSS JOIN generate_series(1, 50) AS n;

INSERT INTO technician (employee_code, full_name)
SELECT 'T-' || n, 'Technician ' || n FROM generate_series(1, 20) AS n;

INSERT INTO intervention
    (creation_key, equipment_id, title, description, priority, status, technician_id, created_at)
SELECT gen_random_uuid(),
       1 + floor(random() * 200)::int,
       'Intervention ' || n,
       repeat('Description of the work. ', 6),
       (ARRAY['low', 'medium', 'high', 'critical'])[1 + floor(random() * 4)::int],
       status,
       CASE WHEN status <> 'open' THEN 1 + floor(random() * 20)::int END,
       -- One every 31.5 minutes, the last one now.
       now() - (50000 - n) * interval '31.5 minutes'
FROM (
    SELECT n,
           CASE
               -- The 1,000 most recent (about three weeks): 60 % are still active.
               WHEN n > 49000 AND draw < 0.25 THEN 'open'
               WHEN n > 49000 AND draw < 0.45 THEN 'assigned'
               WHEN n > 49000 AND draw < 0.60 THEN 'in_progress'
               WHEN draw > 0.97 THEN 'cancelled'
               ELSE 'closed'
           END AS status
    FROM (SELECT n, random() AS draw FROM generate_series(1, 50000) AS n) AS numbers
) AS drawn
ORDER BY n;

-- Q1 also reads the closures.
INSERT INTO closure_operation
    (id, intervention_id, status, report_type, reason, author_id, created_at, completed_at)
SELECT gen_random_uuid(), id, 'completed', 'repair', 'Work completed', 1, created_at, created_at
FROM intervention
WHERE status = 'closed';
