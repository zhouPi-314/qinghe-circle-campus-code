BEGIN;

CREATE TABLE IF NOT EXISTS academic_colleges (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    code varchar(32) NOT NULL,
    name varchar(128) NOT NULL,
    catalog_version varchar(32) NOT NULL DEFAULT 'seed-v1',
    status varchar(16) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (university_id, code),
    UNIQUE (university_id, name),
    UNIQUE (id, university_id),
    CHECK (btrim(code) <> ''),
    CHECK (btrim(name) <> ''),
    CHECK (btrim(catalog_version) <> '')
);

CREATE TABLE IF NOT EXISTS academic_majors (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    college_id bigint NOT NULL,
    code varchar(32) NOT NULL,
    name varchar(128) NOT NULL,
    catalog_version varchar(32) NOT NULL DEFAULT 'seed-v1',
    status varchar(16) NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'inactive')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (university_id, code),
    UNIQUE (university_id, college_id, name),
    UNIQUE (id, university_id),
    UNIQUE (id, college_id, university_id),
    FOREIGN KEY (college_id, university_id)
        REFERENCES academic_colleges(id, university_id) ON DELETE RESTRICT,
    CHECK (btrim(code) <> ''),
    CHECK (btrim(name) <> ''),
    CHECK (btrim(catalog_version) <> '')
);

CREATE INDEX IF NOT EXISTS ix_academic_colleges_university_status
    ON academic_colleges (university_id, status, name);

CREATE INDEX IF NOT EXISTS ix_academic_majors_college_status
    ON academic_majors (university_id, college_id, status, name);

ALTER TABLE student_registry_records
    ADD COLUMN IF NOT EXISTS college_id bigint,
    ADD COLUMN IF NOT EXISTS major_id bigint;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'student_registry_records_college_id_fkey'
          AND conrelid = 'student_registry_records'::regclass
    ) THEN
        ALTER TABLE student_registry_records
            ADD CONSTRAINT student_registry_records_college_id_fkey
            FOREIGN KEY (college_id, university_id)
            REFERENCES academic_colleges(id, university_id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'student_registry_records_major_id_fkey'
          AND conrelid = 'student_registry_records'::regclass
    ) THEN
        ALTER TABLE student_registry_records
            ADD CONSTRAINT student_registry_records_major_id_fkey
            FOREIGN KEY (major_id, college_id, university_id)
            REFERENCES academic_majors(id, college_id, university_id) ON DELETE RESTRICT;
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint
        WHERE conname = 'ck_registry_catalog_pair'
          AND conrelid = 'student_registry_records'::regclass
    ) THEN
        ALTER TABLE student_registry_records
            ADD CONSTRAINT ck_registry_catalog_pair
            CHECK ((college_id IS NULL) = (major_id IS NULL));
    END IF;
END
$$;

ALTER TABLE circulation_requests
    ADD COLUMN IF NOT EXISTS accepted_at timestamptz;

CREATE TABLE IF NOT EXISTS private_conversations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    circulation_request_id bigint NOT NULL,
    participant_low_user_id bigint NOT NULL,
    participant_high_user_id bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (circulation_request_id),
    UNIQUE (id, university_id),
    FOREIGN KEY (circulation_request_id, university_id)
        REFERENCES circulation_requests(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (participant_low_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (participant_high_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    CHECK (participant_low_user_id < participant_high_user_id)
);

CREATE TABLE IF NOT EXISTS private_messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    conversation_id bigint NOT NULL,
    sender_user_id bigint NOT NULL,
    body varchar(500) NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz,
    UNIQUE (id, university_id),
    FOREIGN KEY (conversation_id, university_id)
        REFERENCES private_conversations(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (sender_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    CHECK (btrim(body) <> ''),
    CHECK (char_length(body) <= 500)
);

CREATE INDEX IF NOT EXISTS ix_private_messages_conversation_id
    ON private_messages (conversation_id, id);

CREATE INDEX IF NOT EXISTS ix_private_messages_unread
    ON private_messages (conversation_id, read_at)
    WHERE read_at IS NULL;

CREATE TABLE IF NOT EXISTS private_message_read_cursors (
    conversation_id bigint NOT NULL
        REFERENCES private_conversations(id) ON DELETE RESTRICT,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE RESTRICT,
    last_read_message_id bigint NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (conversation_id, user_id)
);

CREATE TABLE IF NOT EXISTS user_message_blocks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    blocker_user_id bigint NOT NULL,
    blocked_user_id bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (blocker_user_id, blocked_user_id),
    FOREIGN KEY (blocker_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (blocked_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    CHECK (blocker_user_id <> blocked_user_id)
);

CREATE INDEX IF NOT EXISTS ix_user_message_blocks_blocked
    ON user_message_blocks (blocked_user_id, blocker_user_id);

CREATE TABLE IF NOT EXISTS private_message_reports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    university_id bigint NOT NULL REFERENCES universities(id) ON DELETE RESTRICT,
    conversation_id bigint NOT NULL,
    message_id bigint NOT NULL,
    reporter_user_id bigint NOT NULL,
    reason varchar(32) NOT NULL
        CHECK (reason IN ('harassment', 'fraud', 'privacy', 'spam', 'other')),
    detail varchar(500),
    status varchar(16) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'resolved', 'dismissed')),
    reviewed_by_user_id bigint REFERENCES users(id) ON DELETE RESTRICT,
    reviewed_at timestamptz,
    resolution_note varchar(500),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (reporter_user_id, message_id),
    FOREIGN KEY (conversation_id, university_id)
        REFERENCES private_conversations(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (message_id, university_id)
        REFERENCES private_messages(id, university_id) ON DELETE RESTRICT,
    FOREIGN KEY (reporter_user_id, university_id)
        REFERENCES users(id, university_id) ON DELETE RESTRICT,
    CHECK (
        (status = 'open'
            AND reviewed_by_user_id IS NULL
            AND reviewed_at IS NULL
            AND resolution_note IS NULL)
        OR
        (status IN ('resolved', 'dismissed')
            AND reviewed_by_user_id IS NOT NULL
            AND reviewed_at IS NOT NULL
            AND btrim(resolution_note) <> '')
    )
);

CREATE INDEX IF NOT EXISTS ix_private_message_reports_queue
    ON private_message_reports (university_id, status, created_at);

CREATE TABLE IF NOT EXISTS private_message_rate_limits (
    user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
    window_started_at timestamptz NOT NULL,
    sent_count integer NOT NULL DEFAULT 0 CHECK (sent_count BETWEEN 0 AND 20),
    updated_at timestamptz NOT NULL DEFAULT now()
);

COMMIT;
