CREATE TABLE users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('student', 'admin'))
);

CREATE TABLE equipment (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    category    TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'AVAILABLE'
                CHECK (status IN ('AVAILABLE', 'RENTED', 'INACTIVE'))
);

CREATE TABLE rentals (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    equipment_id  INTEGER NOT NULL REFERENCES equipment(id),
    user_id       INTEGER NOT NULL REFERENCES users(id),
    start_date    TEXT NOT NULL,
    end_date      TEXT NOT NULL,
    purpose       TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'REQUESTED'
                  CHECK (status IN ('REQUESTED', 'APPROVED', 'RENTED',
                                    'RETURNED', 'CANCELED', 'REJECTED')),
    reject_reason TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    CHECK (start_date <= end_date)
);

-- 누가 언제 상태를 바꿨는지 남기는 이력
CREATE TABLE rental_logs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    rental_id   INTEGER NOT NULL REFERENCES rentals(id),
    actor_id    INTEGER NOT NULL REFERENCES users(id),
    from_status TEXT,
    to_status   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
