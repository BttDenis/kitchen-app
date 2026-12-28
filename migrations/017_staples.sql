-- Базовые продукты (мёд, масло, соль, чай…): расходуются без рецептов, «Закончилось» / «Заканчивается»,
-- оценка «хватает примерно на N дней» и напоминания «Ещё есть?».
ALTER TABLE products ADD COLUMN staple INTEGER NOT NULL DEFAULT 0 CHECK (staple IN (0, 1));
ALTER TABLE products ADD COLUMN low INTEGER NOT NULL DEFAULT 0 CHECK (low IN (0, 1));     -- «заканчивается»
ALTER TABLE products ADD COLUMN lasts_days INTEGER;                                       -- NULL → по умолчанию
ALTER TABLE products ADD COLUMN confirmed_at TEXT;                                        -- «Есть» → отсчёт заново
-- о чём уже напоминали: повтор только после покупки/ревизии/«Есть» (меняется key)
CREATE TABLE staple_alerts (
    product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('out', 'check')),
    key        TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (product_id, kind, key)
);
-- кнопки у уведомления (Telegram): [{"product_id":…, "name":…}]
ALTER TABLE notifications ADD COLUMN actions TEXT;
