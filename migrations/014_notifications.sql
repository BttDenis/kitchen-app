-- Центр уведомлений: общий список, «прочитано» — у каждого логина своё.
CREATE TABLE notifications (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    text        TEXT,
    kind        TEXT NOT NULL DEFAULT 'info',     -- info | receipt | stock | plan | spoil | ...
    link        TEXT,                             -- вкладка приложения: home | plan | book | shop | bar | fest | nutr
    dedupe_key  TEXT UNIQUE,                      -- повтор с тем же ключом не создаётся
    created_by  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE notification_reads (
    notification_id INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    user            TEXT NOT NULL,
    read_at         TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (notification_id, user)
);
-- чек по receipt_id вносится один раз: source = 'receipt:<id>'
CREATE INDEX idx_events_source ON events(source);
