-- 012: коктейли — отдельно от рецептов: в план, покупки и списание не идут, только сверка с запасами.

CREATE TABLE cocktails (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    grp        TEXT NOT NULL CHECK (grp IN ('Лёгкие со льдом', 'Покрепче со льдом', 'Горячие', 'Без алкоголя')),
    servings   REAL NOT NULL DEFAULT 1 CHECK (servings > 0),
    ice        INTEGER NOT NULL DEFAULT 1 CHECK (ice IN (0, 1)),
    garnish    TEXT,
    note       TEXT,
    steps      TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE cocktail_ingredients (
    id          INTEGER PRIMARY KEY,
    cocktail_id INTEGER NOT NULL REFERENCES cocktails(id) ON DELETE CASCADE,
    product_id  INTEGER NOT NULL REFERENCES products(id),
    position    INTEGER NOT NULL,
    name_raw    TEXT NOT NULL,
    qty         REAL,
    qty_text    TEXT,
    unit        TEXT,
    optional    INTEGER NOT NULL DEFAULT 0 CHECK (optional IN (0, 1))
);
CREATE INDEX cocktail_ingredients_cocktail ON cocktail_ingredients(cocktail_id, position);
CREATE INDEX cocktail_ingredients_product ON cocktail_ingredients(product_id);
