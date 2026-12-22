-- Demo data. Runs once, on an empty database, after 001_schema.sql.
-- The four closed interventions match the reports of samples/mongo/.

INSERT INTO app_user (username, full_name) VALUES
    ('n.khender', 'Noureddine Khender'),
    ('s.alaoui',  'Salma Alaoui'),
    ('y.berrada', 'Youssef Berrada');

INSERT INTO site (code, name) VALUES
    ('FES', 'Fes plant'),
    ('CAS', 'Casablanca plant');

INSERT INTO equipment (site_id, code, name, category)
SELECT site.id, v.code, v.name, v.category
FROM (VALUES
    ('FES', 'PUMP-01', 'Main pump',          'pump'),
    ('FES', 'CONV-01', 'Packing conveyor',   'conveyor'),
    ('FES', 'COMP-01', 'Air compressor',     'compressor'),
    ('CAS', 'PUMP-01', 'Cooling water pump', 'pump'),
    ('CAS', 'MOTOR-01', 'Mixer motor',       'motor'),
    ('CAS', 'PRESS-01', 'Hydraulic press',   'press')
) AS v (site_code, code, name, category)
JOIN site ON site.code = v.site_code;

INSERT INTO technician (employee_code, full_name, is_active) VALUES
    ('T-001', 'Karim Idrissi',  true),
    ('T-002', 'Imane Tazi',     true),
    ('T-003', 'Omar Bennani',   true),
    ('T-004', 'Hassan Lahlou',  false);

INSERT INTO part (reference, name) VALUES
    ('BRG-6204',  'Bearing 6204'),
    ('SEAL-40',   'Mechanical seal 40 mm'),
    ('BELT-A50',  'V-belt A50'),
    ('FILTER-10', 'Oil filter 10 micron'),
    ('FUSE-16A',  'Fuse 16 A');

-- Initial stock: the rows start at zero (foreign key), then each quantity is a
-- "receipt" movement. The last statement of this file adds the movements up.
INSERT INTO stock (site_id, part_id)
SELECT site.id, part.id FROM site CROSS JOIN part;

INSERT INTO stock_movement
    (operation_key, site_id, part_id, kind, physical_delta, reserved_delta, author_id, created_at)
SELECT gen_random_uuid(), site.id, part.id, 'receipt', v.quantity, 0, app_user.id,
       '2026-11-02 08:00+01'
FROM (VALUES
    ('FES', 'BRG-6204',  2),   -- 1 left after the repair below
    ('FES', 'SEAL-40',   5),
    ('FES', 'BELT-A50',  8),
    ('FES', 'FILTER-10', 12),
    ('FES', 'FUSE-16A',  30),
    ('CAS', 'BRG-6204',  6),
    ('CAS', 'SEAL-40',   1),
    ('CAS', 'BELT-A50',  4),
    ('CAS', 'FILTER-10', 10),
    ('CAS', 'FUSE-16A',  20)
) AS v (site_code, reference, quantity)
JOIN site ON site.code = v.site_code
JOIN part ON part.reference = v.reference
JOIN app_user ON app_user.username = 'n.khender';

-- Closed interventions.
INSERT INTO intervention
    (id, creation_key, equipment_id, title, description, priority, status, technician_id, created_at)
SELECT v.id::uuid, gen_random_uuid(), equipment.id, v.title, v.description, v.priority,
       'closed', technician.id, v.created_at::timestamptz
FROM (VALUES
    ('10000000-0000-4000-8000-000000000001', 'FES', 'PUMP-01', 'Quarterly pump inspection',
     'Planned inspection', 'medium', 'T-001', '2026-11-09 08:00+01'),
    ('10000000-0000-4000-8000-000000000002', 'CAS', 'PRESS-01', 'Press safety inspection',
     'Planned inspection', 'low', 'T-002', '2026-11-16 08:00+01'),
    ('10000000-0000-4000-8000-000000000003', 'FES', 'CONV-01', 'Abnormal noise on conveyor',
     'Noise near the drive roller', 'high', 'T-001', '2026-11-23 08:00+01'),
    ('10000000-0000-4000-8000-000000000004', 'CAS', 'MOTOR-01', 'Motor stops at random',
     'Stops two or three times a day', 'critical', 'T-003', '2026-12-01 08:00+01')
) AS v (id, site_code, equipment_code, title, description, priority, employee_code, created_at)
JOIN site ON site.code = v.site_code
JOIN equipment ON equipment.site_id = site.id AND equipment.code = v.equipment_code
JOIN technician ON technician.employee_code = v.employee_code;

-- Full history: each intervention goes through the four statuses.
INSERT INTO status_event (intervention_id, from_status, to_status, author_id, reason, created_at)
SELECT intervention.id, v.from_status, v.to_status, app_user.id, v.reason,
       intervention.created_at + v.delay::interval
FROM intervention
CROSS JOIN (VALUES
    (1, NULL,          'open',        'Intervention created', '0 hours'),
    (2, 'open',        'assigned',    'Technician assigned',  '2 hours'),
    (3, 'assigned',    'in_progress', 'Work started',         '24 hours'),
    (4, 'in_progress', 'closed',      'Work completed',       '28 hours')
) AS v (step, from_status, to_status, reason, delay)
JOIN app_user ON app_user.username = 'n.khender'
ORDER BY intervention.created_at, v.step;

-- One completed closure operation each. Its ID is the _id of the MongoDB report.
INSERT INTO closure_operation
    (id, intervention_id, status, report_type, reason, author_id, created_at, completed_at)
SELECT v.id::uuid, intervention.id, 'completed', v.report_type, 'Work completed', app_user.id,
       intervention.created_at + interval '28 hours',
       intervention.created_at + interval '28 hours'
FROM (VALUES
    ('20000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000001', 'inspection'),
    ('20000000-0000-4000-8000-000000000002', '10000000-0000-4000-8000-000000000002', 'inspection'),
    ('20000000-0000-4000-8000-000000000003', '10000000-0000-4000-8000-000000000003', 'repair'),
    ('20000000-0000-4000-8000-000000000004', '10000000-0000-4000-8000-000000000004', 'repair')
) AS v (id, intervention_id, report_type)
JOIN intervention ON intervention.id = v.intervention_id::uuid
JOIN app_user ON app_user.username = 'n.khender';

-- The conveyor repair used one bearing: reserved, then consumed at closure.
INSERT INTO reservation (id, intervention_id, status, author_id, created_at)
SELECT '30000000-0000-4000-8000-000000000001', intervention.id, 'consumed', app_user.id,
       intervention.created_at + interval '25 hours'
FROM intervention
JOIN app_user ON app_user.username = 'n.khender'
WHERE intervention.id = '10000000-0000-4000-8000-000000000003';

INSERT INTO reservation_line (reservation_id, site_id, part_id, quantity)
SELECT '30000000-0000-4000-8000-000000000001', site.id, part.id, 1
FROM site, part
WHERE site.code = 'FES' AND part.reference = 'BRG-6204';

INSERT INTO stock_movement
    (operation_key, site_id, part_id, kind, physical_delta, reserved_delta,
     reservation_id, author_id, created_at)
SELECT reservation.id, line.site_id, line.part_id, v.kind,
       v.physical_sign * line.quantity, v.reserved_sign * line.quantity,
       reservation.id, reservation.author_id, intervention.created_at + v.delay::interval
FROM reservation
JOIN reservation_line AS line ON line.reservation_id = reservation.id
JOIN intervention ON intervention.id = reservation.intervention_id
CROSS JOIN (VALUES
    (1, 'reserve',  0,  1, '25 hours'),
    (2, 'consume', -1, -1, '28 hours')
) AS v (step, kind, physical_sign, reserved_sign, delay)
ORDER BY v.step;

-- The stock is the sum of its movements.
UPDATE stock
SET physical_qty = total.physical, reserved_qty = total.reserved
FROM (
    SELECT site_id, part_id, sum(physical_delta) AS physical, sum(reserved_delta) AS reserved
    FROM stock_movement
    GROUP BY site_id, part_id
) AS total
WHERE stock.site_id = total.site_id AND stock.part_id = total.part_id;
