"""SQLite через stdlib: подключение и простые миграции по файлам migrations/NNN_*.sql."""
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(os.environ.get("KITCHEN_DB", Path(__file__).resolve().parent.parent / "data" / "kitchen.db"))
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


@contextmanager
def transaction():
    """Соединение с одной транзакцией: commit при успехе, rollback при ошибке, затем close."""
    conn = connect()
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def migrate() -> list[str]:
    """Применяет ещё не применённые миграции по порядку. Возвращает список применённых."""
    applied_now = []
    conn = connect()
    with conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
        )
        done = {r["name"] for r in conn.execute("SELECT name FROM schema_migrations")}
        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in done:
                continue
            conn.executescript("BEGIN;\n" + path.read_text(encoding="utf-8") + "\nCOMMIT;")
            conn.execute("INSERT INTO schema_migrations(name) VALUES (?)", (path.name,))
            conn.commit()
            applied_now.append(path.name)
    conn.close()
    return applied_now
