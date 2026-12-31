-- В чём измерено «съедено» (intake.servings): порц, бокал или единица продукта (г, мл, шт…).
-- NULL — количество не показываем: оно уже в названии («хлеб 2 куска») или неизвестно.
ALTER TABLE intake ADD COLUMN unit TEXT;
UPDATE intake SET unit='порц' WHERE servings IS NOT NULL AND plan_id IS NOT NULL;
UPDATE intake SET unit='порц' WHERE event_id IN
    (SELECT id FROM events WHERE source LIKE 'eat:recipe:%' OR source LIKE 'eat:holiday_dish:%');
UPDATE intake SET unit='бокал' WHERE event_id IN (SELECT id FROM events WHERE source LIKE 'eat:cocktail:%');
-- Продукт: единица самого продукта — кроме случаев, когда списано заметно другое число (ввели в других единицах).
UPDATE intake SET unit=(SELECT p.unit FROM events e JOIN products p ON e.source='eat:product:' || p.id WHERE e.id=intake.event_id)
WHERE event_id IN (SELECT id FROM events WHERE source LIKE 'eat:product:%')
  AND NOT EXISTS (SELECT 1 FROM event_lines l WHERE l.event_id=intake.event_id GROUP BY l.event_id
                  HAVING ABS(-SUM(l.delta) - (SELECT SUM(x.servings) FROM intake x WHERE x.event_id=intake.event_id)) > 0.01);
