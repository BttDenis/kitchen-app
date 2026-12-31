-- Разовые пункты покупок: заметка; кто добавил.
ALTER TABLE shopping_extra ADD COLUMN note TEXT;
ALTER TABLE shopping_extra ADD COLUMN created_by TEXT;
-- «Куплено» больше не раздел: отметка прячет пункт, пока не придёт событие запасов по продукту
-- (чек/ревизия/поправка), пока его снова не отметят «закончилось/заканчивается», или (для плана) 3 дня.
-- kind: plan | staple. Старые «вечные» галочки удаляем.
DELETE FROM shopping_checks;
ALTER TABLE shopping_checks ADD COLUMN kind TEXT NOT NULL DEFAULT 'plan';
DELETE FROM shopping_extra WHERE done=1;
