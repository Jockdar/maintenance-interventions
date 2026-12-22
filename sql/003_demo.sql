-- Data for the demonstration, loaded only by scripts/reset_demo.py, after 001 and 002.
-- Nine interventions that are not closed, five of them ready for the scenarios of README.md.
-- Their IDs are fixed, so their addresses never change. Their dates are relative to now.

CREATE TEMPORARY TABLE demo (
    id uuid, site_code text, equipment_code text, title text, description text,
    priority text, employee_code text,
    -- When each status began, in hours before now. NULL: this status was not reached.
    open_ago int, assigned_ago int, started_ago int, cancelled_ago int
) ON COMMIT DROP;

INSERT INTO demo VALUES
    -- S1: assigned, needs several parts.
    ('40000000-0000-4000-8000-000000000001', 'FES', 'PUMP-01', 'Vibration on the main pump',
     'Strong vibration at full speed', 'high', 'T-001', 50, 26, NULL, NULL),
    -- S2: two interventions of the same site, both need the last bearing.
    ('40000000-0000-4000-8000-000000000021', 'FES', 'CONV-01', 'Conveyor roller blocked',
     'The second roller no longer turns', 'high', 'T-002', 30, 6, NULL, NULL),
    ('40000000-0000-4000-8000-000000000022', 'FES', 'COMP-01', 'Compressor overheating',
     'Hot after 20 minutes of work', 'critical', 'T-003', 28, 5, NULL, NULL),
    -- S3: holds two filters, to be cancelled.
    ('40000000-0000-4000-8000-000000000003', 'FES', 'COMP-01', 'Compressor filter change',
     'Planned replacement of both filters', 'low', 'T-002', 120, 96, NULL, NULL),
    -- S5: in progress and holds one seal, to be closed with the simulated interruption.
    ('40000000-0000-4000-8000-000000000005', 'FES', 'PUMP-01', 'Oil leak at the pump seal',
     'Oil on the floor under the pump', 'high', 'T-001', 75, 51, 3, NULL),
    -- Other interventions, so that the lists look like a normal week.
    ('40000000-0000-4000-8000-000000000091', 'CAS', 'PUMP-01', 'Low cooling water pressure',
     '2.1 bar instead of 3 bar', 'critical', NULL, 4, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000092', 'FES', 'CONV-01', 'Conveyor chain greasing',
     'Monthly greasing', 'low', NULL, 22, NULL, NULL, NULL),
    ('40000000-0000-4000-8000-000000000093', 'CAS', 'MOTOR-01', 'Mixer belt slipping',
     'Loss of speed under load', 'medium', 'T-003', 99, 74, 2, NULL),
    ('40000000-0000-4000-8000-000000000094', 'CAS', 'PRESS-01', 'Press guard adjustment',
     '', 'medium', 'T-002', 170, 150, NULL, 145);

INSERT INTO intervention
    (id, creation_key, equipment_id, title, description, priority, status, technician_id, created_at)
SELECT demo.id, gen_random_uuid(), equipment.id, demo.title, demo.description, demo.priority,
       CASE
           WHEN cancelled_ago IS NOT NULL THEN 'cancelled'
           WHEN started_ago IS NOT NULL THEN 'in_progress'
           WHEN assigned_ago IS NOT NULL THEN 'assigned'
           ELSE 'open'
       END,
       technician.id, now() - make_interval(hours => open_ago)
FROM demo
JOIN site ON site.code = demo.site_code
JOIN equipment ON equipment.site_id = site.id AND equipment.code = demo.equipment_code
LEFT JOIN technician ON technician.employee_code = demo.employee_code;

-- The history, from the oldest event to the newest one.
INSERT INTO status_event (intervention_id, from_status, to_status, author_id, reason, created_at)
SELECT demo.id, v.from_status, v.to_status, app_user.id, v.reason,
       now() - make_interval(hours => v.hours_ago)
FROM demo
CROSS JOIN LATERAL (VALUES
    (NULL,       'open',        's.alaoui',  'Reported by the workshop',        open_ago),
    ('open',     'assigned',    'n.khender', 'Technician available',            assigned_ago),
    ('assigned', 'in_progress', 'y.berrada', 'Work started',                    started_ago),
    ('assigned', 'cancelled',   'n.khender', 'Already adjusted by the operator', cancelled_ago)
) AS v (from_status, to_status, username, reason, hours_ago)
JOIN app_user ON app_user.username = v.username
WHERE v.hours_ago IS NOT NULL
ORDER BY v.hours_ago DESC, demo.id;

-- The reserved parts: a reservation, its line and its movement.
CREATE TEMPORARY TABLE demo_part (
    reservation_id uuid, intervention_id uuid, reference text, quantity int, hours_ago int
) ON COMMIT DROP;

INSERT INTO demo_part VALUES
    ('50000000-0000-4000-8000-000000000003', '40000000-0000-4000-8000-000000000003', 'FILTER-10', 2, 95),
    ('50000000-0000-4000-8000-000000000005', '40000000-0000-4000-8000-000000000005', 'SEAL-40',   1, 50),
    ('50000000-0000-4000-8000-000000000093', '40000000-0000-4000-8000-000000000093', 'BELT-A50',  1, 73);

INSERT INTO reservation (id, intervention_id, author_id, created_at)
SELECT reservation_id, intervention_id, app_user.id, now() - make_interval(hours => hours_ago)
FROM demo_part JOIN app_user ON app_user.username = 'n.khender';

INSERT INTO reservation_line (reservation_id, site_id, part_id, quantity)
SELECT demo_part.reservation_id, site.id, part.id, demo_part.quantity
FROM demo_part
JOIN demo ON demo.id = demo_part.intervention_id
JOIN site ON site.code = demo.site_code
JOIN part ON part.reference = demo_part.reference;

INSERT INTO stock_movement
    (operation_key, site_id, part_id, kind, physical_delta, reserved_delta,
     reservation_id, author_id, created_at)
SELECT reservation.id, line.site_id, line.part_id, 'reserve', 0, line.quantity,
       reservation.id, reservation.author_id, reservation.created_at
FROM demo_part
JOIN reservation ON reservation.id = demo_part.reservation_id
JOIN reservation_line AS line ON line.reservation_id = reservation.id
ORDER BY reservation.created_at;

UPDATE stock
SET reserved_qty = stock.reserved_qty + line.quantity
FROM demo_part
JOIN reservation_line AS line ON line.reservation_id = demo_part.reservation_id
WHERE stock.site_id = line.site_id AND stock.part_id = line.part_id;
