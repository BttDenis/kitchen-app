-- 006: Хлеб (срок годности), Азиатское, Чай/кофе/какао, Снеки, Хозтовары (не еда).

ALTER TABLE categories ADD COLUMN is_food INTEGER NOT NULL DEFAULT 1 CHECK (is_food IN (0, 1));
ALTER TABLE products ADD COLUMN shelf_days INTEGER;   -- срок годности после покупки, дней (для хлеба)

INSERT INTO categories(name, icon, sort, is_food) VALUES
    ('Хлеб', '🍞', 95, 1),
    ('Азиатское', '🍜', 115, 1),
    ('Снеки', '🥨', 165, 1),
    ('Чай, кофе и какао', '☕', 175, 1),
    ('Хозтовары', '🧽', 190, 0);

UPDATE categories SET icon = '🥖' WHERE name = 'Мука и выпечка';
