-- 008: «Очередь» — временный список блюд по порядку, без дат. План не затрагивает.

CREATE TABLE recipe_queue (
    id         INTEGER PRIMARY KEY,
    recipe_id  INTEGER NOT NULL UNIQUE REFERENCES recipes(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL,
    added_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
