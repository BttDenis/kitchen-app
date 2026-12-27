-- 011: праздники — отдельное меню на событие (Новый год и т.п.). В план, покупки и запасы не попадает.

CREATE TABLE holiday_events (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    date       TEXT NOT NULL,
    guests     REAL NOT NULL DEFAULT 2 CHECK (guests > 0),
    note       TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE holiday_dishes (
    id         INTEGER PRIMARY KEY,
    event_id   INTEGER NOT NULL REFERENCES holiday_events(id) ON DELETE CASCADE,
    recipe_id  INTEGER NOT NULL REFERENCES recipes(id),
    section    TEXT NOT NULL CHECK (section IN ('Закуски', 'Горячее', 'Салаты', 'Гарниры', 'Десерты', 'Напитки')),
    position   INTEGER NOT NULL,
    note       TEXT,
    status     TEXT NOT NULL DEFAULT 'discuss' CHECK (status IN ('approved', 'discuss')),
    prep       TEXT NOT NULL DEFAULT '[]',   -- JSON [{"day": "YYYY-MM-DD", "text": "..."}]
    added_at   TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (event_id, recipe_id)
);
CREATE INDEX holiday_dishes_event ON holiday_dishes(event_id, section, position);
