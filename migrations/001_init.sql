-- 001_init: базовая схема кухни.
-- Остатки (stock) выводятся из событий (events + event_lines):
-- stock — это кэш, который пересчитывается из событий; v_stock_from_events — источник правды.

PRAGMA foreign_keys = ON;

CREATE TABLE products (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    category      TEXT,
    unit          TEXT NOT NULL DEFAULT 'g',          -- g | ml | pcs
    track_mode    TEXT NOT NULL DEFAULT 'count'
                  CHECK (track_mode IN ('count', 'weight', 'presence')),
    kcal_100g     REAL,
    protein_100g  REAL,
    fat_100g      REAL,
    carbs_100g    REAL,
    aliases       TEXT NOT NULL DEFAULT '[]'          -- JSON-массив названий из чеков
                  CHECK (json_valid(aliases)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE events (
    id          INTEGER PRIMARY KEY,
    type        TEXT NOT NULL
                CHECK (type IN ('purchase', 'cooked', 'photo_audit', 'adjust', 'waste')),
    date        TEXT NOT NULL,                        -- ISO-дата события
    source      TEXT,                                 -- receipt:<id>, plan:<id>, manual, photo ...
    created_by  TEXT,
    note        TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX idx_events_date ON events(date);

CREATE TABLE event_lines (
    id          INTEGER PRIMARY KEY,
    event_id    INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    delta       REAL NOT NULL,                        -- + приход, − расход
    unit        TEXT NOT NULL
);
CREATE INDEX idx_event_lines_product ON event_lines(product_id);

CREATE TABLE stock (
    product_id   INTEGER PRIMARY KEY REFERENCES products(id),
    qty          REAL NOT NULL DEFAULT 0,
    unit         TEXT NOT NULL,
    confidence   TEXT NOT NULL DEFAULT 'approx'
                 CHECK (confidence IN ('exact', 'approx', 'check')),
    spoils_soon  INTEGER NOT NULL DEFAULT 0 CHECK (spoils_soon IN (0, 1)),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE VIEW v_stock_from_events AS
SELECT el.product_id, SUM(el.delta) AS qty, el.unit, MAX(e.date) AS last_event_date
FROM event_lines el JOIN events e ON e.id = el.event_id
GROUP BY el.product_id, el.unit;

CREATE TABLE recipes (
    id                 INTEGER PRIMARY KEY,
    name               TEXT NOT NULL UNIQUE,
    instructions       TEXT,
    servings           REAL NOT NULL DEFAULT 1,
    kcal_portion       REAL,
    protein_portion    REAL,
    fat_portion        REAL,
    carbs_portion      REAL,
    tags               TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(tags)),
    created_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE recipe_ingredients (
    id          INTEGER PRIMARY KEY,
    recipe_id   INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    qty         REAL NOT NULL,                        -- на весь рецепт (recipes.servings порций)
    unit        TEXT NOT NULL,
    optional    INTEGER NOT NULL DEFAULT 0 CHECK (optional IN (0, 1))
);

CREATE TABLE plan (
    id         INTEGER PRIMARY KEY,
    date       TEXT NOT NULL,
    meal       TEXT,                                  -- breakfast | lunch | dinner | snack
    recipe_id  INTEGER NOT NULL REFERENCES recipes(id),
    servings   REAL NOT NULL DEFAULT 2,
    status     TEXT NOT NULL DEFAULT 'planned'
               CHECK (status IN ('planned', 'cooked', 'skipped'))
);
CREATE INDEX idx_plan_date ON plan(date);

CREATE TABLE shopping_extra (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    product_id  INTEGER REFERENCES products(id),
    qty         REAL,
    unit        TEXT,
    done        INTEGER NOT NULL DEFAULT 0 CHECK (done IN (0, 1)),
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE people (
    id            INTEGER PRIMARY KEY,
    name          TEXT NOT NULL UNIQUE,
    kcal_target   REAL,
    protein_target REAL,
    fat_target    REAL,
    carbs_target  REAL
);

CREATE TABLE intake (
    id         INTEGER PRIMARY KEY,
    person_id  INTEGER NOT NULL REFERENCES people(id),
    date       TEXT NOT NULL,
    what       TEXT NOT NULL,
    plan_id    INTEGER REFERENCES plan(id),
    kcal       REAL,
    protein    REAL,
    fat        REAL,
    carbs      REAL
);
CREATE INDEX idx_intake_person_date ON intake(person_id, date);

CREATE TABLE insights (
    id          INTEGER PRIMARY KEY,
    date        TEXT NOT NULL DEFAULT (date('now')),
    kind        TEXT,                                 -- waste | nutrition | shopping ...
    text        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE receipts (
    id          INTEGER PRIMARY KEY,
    store       TEXT,                                 -- rewe | netto | kaufland ...
    date        TEXT,
    file_path   TEXT,
    status      TEXT NOT NULL DEFAULT 'new'
                CHECK (status IN ('new', 'parsed', 'imported', 'error', 'ignored')),
    raw_text    TEXT,
    external_id TEXT UNIQUE,                          -- id письма, чтобы не импортировать дважды
    event_id    INTEGER REFERENCES events(id),
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
