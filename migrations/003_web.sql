-- 003_web: питание из приготовленного блюда, отметки в списке покупок.

ALTER TABLE intake ADD COLUMN event_id INTEGER REFERENCES events(id);   -- автозапись из mark_cooked
ALTER TABLE intake ADD COLUMN servings REAL;                            -- сколько порций съел человек

-- отмеченные (купленные) пункты вычисляемого списка покупок; extra отмечаются в shopping_extra.done
CREATE TABLE shopping_checks (
    name        TEXT PRIMARY KEY,
    checked_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
