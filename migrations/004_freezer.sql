-- 004_freezer: заморозка части запаса и режим разморозки продукта.

-- строка события относится к замороженной части запаса
ALTER TABLE event_lines ADD COLUMN frozen INTEGER NOT NULL DEFAULT 0 CHECK (frozen IN (0, 1));
-- кэш: сколько из stock.qty лежит в морозилке
ALTER TABLE stock ADD COLUMN frozen_qty REAL NOT NULL DEFAULT 0;
-- как размораживать: fridge — накануне в холодильник, room — за 1–2 ч при комнатной, none — сразу из морозилки;
-- NULL — по умолчанию для категории
ALTER TABLE products ADD COLUMN defrost TEXT CHECK (defrost IN ('fridge', 'room', 'none'));

DROP VIEW v_stock_from_events;
CREATE VIEW v_stock_from_events AS
SELECT el.product_id, SUM(el.delta) AS qty,
       SUM(CASE WHEN el.frozen = 1 THEN el.delta ELSE 0 END) AS frozen_qty,
       el.unit, MAX(e.date) AS last_event_date
FROM event_lines el JOIN events e ON e.id = el.event_id
WHERE e.undone_at IS NULL
GROUP BY el.product_id, el.unit;
