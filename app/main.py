"""Kitchen app — этап 1: только /health и схема БД."""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    db.migrate()
    yield


app = FastAPI(title="Kitchen", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)


@app.get("/health")
def health():
    with db.connect() as conn:
        conn.execute("SELECT 1").fetchone()
        migrations = [r["name"] for r in conn.execute("SELECT name FROM schema_migrations ORDER BY name")]
    return {"status": "ok", "migrations": migrations}
