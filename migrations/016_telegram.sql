-- Telegram-бот уведомлений: привязка чатов по одноразовому коду и очередь отправки.
CREATE TABLE telegram_links (
    user       TEXT PRIMARY KEY CHECK (user IN ('denis', 'lana')),
    chat_id    INTEGER NOT NULL,
    linked_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE telegram_codes (
    code       TEXT PRIMARY KEY,
    user       TEXT NOT NULL CHECK (user IN ('denis', 'lana')),
    expires_at TEXT NOT NULL,
    used_at    TEXT
);
CREATE TABLE telegram_outbox (
    id              INTEGER PRIMARY KEY,
    notification_id INTEGER NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    user            TEXT NOT NULL,
    tries           INTEGER NOT NULL DEFAULT 0,
    next_try_at     TEXT NOT NULL DEFAULT (datetime('now')),
    sent_at         TEXT,
    error           TEXT,
    UNIQUE (notification_id, user)
);
CREATE INDEX idx_tg_outbox_pending ON telegram_outbox(sent_at, next_try_at);
