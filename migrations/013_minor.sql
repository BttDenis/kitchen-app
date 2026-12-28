-- Второстепенные продукты: в «Дома» прячутся под «▸ Ещё N» внутри своей категории.
ALTER TABLE products ADD COLUMN minor INTEGER NOT NULL DEFAULT 0 CHECK (minor IN (0, 1));
