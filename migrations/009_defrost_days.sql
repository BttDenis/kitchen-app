-- 009: срок разморозки в холодильнике у продукта (NULL = накануне) и «покупается замороженным».

ALTER TABLE products ADD COLUMN defrost_days INTEGER CHECK (defrost_days BETWEEN 1 AND 4);
ALTER TABLE products ADD COLUMN buy_frozen INTEGER NOT NULL DEFAULT 0 CHECK (buy_frozen IN (0, 1));
