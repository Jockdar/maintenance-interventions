-- Schema of the application: tables, constraints and indexes.

CREATE TABLE app_user (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username  text NOT NULL UNIQUE,
    full_name text NOT NULL
);

CREATE TABLE site (
    id   bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code text NOT NULL UNIQUE,
    name text NOT NULL
);

CREATE TABLE equipment (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    site_id  bigint NOT NULL REFERENCES site (id),
    code     text NOT NULL,
    name     text NOT NULL,
    category text NOT NULL,
    UNIQUE (site_id, code)
);

CREATE TABLE technician (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    employee_code text NOT NULL UNIQUE,
    full_name     text NOT NULL,
    is_active     boolean NOT NULL DEFAULT true
);

CREATE TABLE part (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference text NOT NULL UNIQUE,
    name      text NOT NULL
);

CREATE TABLE stock (
    site_id      bigint NOT NULL REFERENCES site (id),
    part_id      bigint NOT NULL REFERENCES part (id),
    physical_qty integer NOT NULL DEFAULT 0 CHECK (physical_qty >= 0),
    reserved_qty integer NOT NULL DEFAULT 0 CHECK (reserved_qty >= 0),
    PRIMARY KEY (site_id, part_id),
    CONSTRAINT stock_available_not_negative CHECK (reserved_qty <= physical_qty)
);

CREATE TABLE intervention (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    creation_key  uuid NOT NULL UNIQUE,
    external_ref  text UNIQUE,
    equipment_id  bigint NOT NULL REFERENCES equipment (id),
    title         text NOT NULL,
    description   text NOT NULL DEFAULT '',
    priority      text NOT NULL
        CHECK (priority IN ('low', 'medium', 'high', 'critical')),
    status        text NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'assigned', 'in_progress', 'closed', 'cancelled')),
    technician_id bigint REFERENCES technician (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT technician_required_after_assignment
        CHECK (status IN ('open', 'cancelled') OR technician_id IS NOT NULL)
);

CREATE TABLE status_event (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    intervention_id uuid NOT NULL REFERENCES intervention (id),
    from_status     text,
    to_status       text NOT NULL,
    author_id       bigint NOT NULL REFERENCES app_user (id),
    reason          text NOT NULL CHECK (btrim(reason) <> ''),
    created_at      timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT one_event_per_status UNIQUE (intervention_id, to_status),
    CONSTRAINT allowed_transition CHECK (
        coalesce(from_status, '') || '>' || to_status IN (
            '>open',
            'open>assigned', 'assigned>in_progress', 'in_progress>closed',
            'open>cancelled', 'assigned>cancelled', 'in_progress>cancelled'
        )
    )
);

CREATE UNIQUE INDEX one_final_event_per_intervention
    ON status_event (intervention_id)
    WHERE to_status IN ('closed', 'cancelled');

CREATE TABLE reservation (
    id              uuid PRIMARY KEY,
    intervention_id uuid NOT NULL REFERENCES intervention (id),
    status          text NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'consumed', 'released')),
    author_id       bigint NOT NULL REFERENCES app_user (id),
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE reservation_line (
    reservation_id uuid NOT NULL REFERENCES reservation (id),
    site_id        bigint NOT NULL,
    part_id        bigint NOT NULL,
    quantity       integer NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (reservation_id, part_id),
    FOREIGN KEY (site_id, part_id) REFERENCES stock (site_id, part_id)
);

CREATE TABLE stock_movement (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    operation_key  uuid NOT NULL,
    site_id        bigint NOT NULL,
    part_id        bigint NOT NULL,
    kind           text NOT NULL
        CHECK (kind IN ('receipt', 'adjustment', 'reserve', 'release', 'consume')),
    physical_delta integer NOT NULL,
    reserved_delta integer NOT NULL,
    reservation_id uuid REFERENCES reservation (id),
    author_id      bigint NOT NULL REFERENCES app_user (id),
    created_at     timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (site_id, part_id) REFERENCES stock (site_id, part_id),
    CONSTRAINT movement_applied_once UNIQUE (operation_key, site_id, part_id, kind)
);

CREATE TABLE closure_operation (
    id              uuid PRIMARY KEY,
    intervention_id uuid NOT NULL UNIQUE REFERENCES intervention (id),
    status          text NOT NULL DEFAULT 'pending',
    report_type     text NOT NULL CHECK (report_type IN ('inspection', 'repair')),
    report_payload  jsonb,
    reason          text NOT NULL CHECK (btrim(reason) <> ''),
    author_id       bigint NOT NULL REFERENCES app_user (id),
    created_at      timestamptz NOT NULL DEFAULT now(),
    completed_at    timestamptz,
    CONSTRAINT closure_state CHECK (
        (status = 'pending' AND report_payload IS NOT NULL AND completed_at IS NULL)
        OR
        (status = 'completed' AND report_payload IS NULL AND completed_at IS NOT NULL)
    )
);

CREATE TABLE import_run (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind       text NOT NULL CHECK (kind IN ('equipment_json', 'requests_xml')),
    filename   text NOT NULL,
    accepted   boolean NOT NULL,
    file_error text,
    author_id  bigint NOT NULL REFERENCES app_user (id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (accepted = (file_error IS NULL))
);

CREATE TABLE import_line (
    import_run_id bigint NOT NULL REFERENCES import_run (id),
    position      integer NOT NULL,
    record_key    text NOT NULL,
    outcome       text NOT NULL
        CHECK (outcome IN ('inserted', 'updated', 'skipped', 'rejected')),
    reason        text NOT NULL,
    PRIMARY KEY (import_run_id, position)
);

CREATE INDEX intervention_status_created_idx ON intervention (status, created_at DESC, id DESC);
CREATE INDEX intervention_equipment_idx ON intervention (equipment_id);
CREATE INDEX intervention_technician_idx ON intervention (technician_id);
CREATE INDEX reservation_intervention_idx ON reservation (intervention_id);
CREATE INDEX stock_movement_part_idx ON stock_movement (site_id, part_id, id);
