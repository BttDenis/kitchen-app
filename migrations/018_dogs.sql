-- Кормление собак: расход корма считается сам (app/dogs.py), руками вносятся только остатки и покупки.
-- Корм — обычный продукт с отметкой dog_food: dry — сухой (г), wet — замороженные бруски паштета (шт).
ALTER TABLE products ADD COLUMN dog_food TEXT CHECK (dog_food IN ('dry', 'wet'));

INSERT OR IGNORE INTO categories(name, icon, sort, is_food) VALUES ('Собаки', '🐶', 195, 0);
INSERT OR IGNORE INTO products(name, category, unit, track_mode) VALUES
    ('Сухой корм для собак', 'Собаки', 'г', 'weight'),
    ('Паштет для собак, брусок', 'Собаки', 'шт', 'count');
UPDATE products SET dog_food = 'dry' WHERE name = 'Сухой корм для собак';
UPDATE products SET dog_food = 'wet', buy_frozen = 1, defrost = 'fridge' WHERE name = 'Паштет для собак, брусок';

-- dry_g — на одно кормление; spread_g — обычный разброс ±; wet_per_meal — брусков на всех за кормление.
-- notify=false: расход считается, уведомления молчат, пока остатки не сверены.
INSERT OR IGNORE INTO settings(key, value) VALUES ('dog_feeding',
    '{"dogs":[{"name":"Эльза","dry_g":170},{"name":"Луна","dry_g":130}],"spread_g":25,"meals_per_day":2,"wet_per_meal":1,"notify":false,"warn_days":7}');
