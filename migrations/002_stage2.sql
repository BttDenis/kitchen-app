-- 002_stage2: поля для импорта планера, отмены событий, рецептов с соусом/шагами.

ALTER TABLE products ADD COLUMN note TEXT;

ALTER TABLE stock ADD COLUMN expires TEXT;

ALTER TABLE events ADD COLUMN undone_at TEXT;
ALTER TABLE events ADD COLUMN plan_id INTEGER REFERENCES plan(id);

ALTER TABLE recipes ADD COLUMN type TEXT;
ALTER TABLE recipes ADD COLUMN time TEXT;
ALTER TABLE recipes ADD COLUMN steps TEXT NOT NULL DEFAULT '[]';
ALTER TABLE recipes ADD COLUMN fiber_portion REAL;

-- recipe_ingredients пересоздаём (данных ещё нет): количество может быть текстом («пара горстей»).
DROP TABLE recipe_ingredients;
CREATE TABLE recipe_ingredients (
    id          INTEGER PRIMARY KEY,
    recipe_id   INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    position    INTEGER NOT NULL DEFAULT 0,
    section     TEXT NOT NULL DEFAULT 'main',          -- main | sauce | side
    name_raw    TEXT NOT NULL,                         -- как написано в рецепте
    qty         REAL,                                  -- числовая оценка (середина диапазона) или NULL
    qty_text    TEXT,                                  -- исходный текст количества
    unit        TEXT,                                  -- исходная единица
    optional    INTEGER NOT NULL DEFAULT 0 CHECK (optional IN (0, 1))
);
CREATE INDEX idx_recipe_ingredients_recipe ON recipe_ingredients(recipe_id);

ALTER TABLE plan ADD COLUMN note TEXT;

ALTER TABLE people ADD COLUMN fiber_target REAL;
ALTER TABLE intake ADD COLUMN fiber REAL;

ALTER TABLE shopping_extra ADD COLUMN qty_text TEXT;

DROP VIEW v_stock_from_events;
CREATE VIEW v_stock_from_events AS
SELECT el.product_id, SUM(el.delta) AS qty, el.unit, MAX(e.date) AS last_event_date
FROM event_lines el JOIN events e ON e.id = el.event_id
WHERE e.undone_at IS NULL
GROUP BY el.product_id, el.unit;
