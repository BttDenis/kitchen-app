-- 007: настройки (JSON-значения) и список кухонной техники.

CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL CHECK (json_valid(value)),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

INSERT INTO settings(key, value) VALUES
    ('kitchen_equipment',
     '["сковородка","кастрюли","плита","духовка","аэрогриль","тостер","SodaStream","миксер","венчик"]');
