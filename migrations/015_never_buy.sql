-- Не покупаем (вода из-под крана и т. п.): не попадает в «Покупки» и в «нет дома, нужно для плана».
ALTER TABLE products ADD COLUMN never_buy INTEGER NOT NULL DEFAULT 0 CHECK (never_buy IN (0, 1));
