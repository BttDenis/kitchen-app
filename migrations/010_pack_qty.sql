-- 010: сколько единиц продукта в одной банке/пачке/упаковке (шпроты: 1 банка = 160 г).

ALTER TABLE products ADD COLUMN pack_qty REAL CHECK (pack_qty > 0);
